from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
from datetime import datetime
from pathlib import Path
from xml.etree import ElementTree as ET

from PIL import Image
from common import (
    GENERATED_ROOT,
    GROUND_TRUTH_TEXT_ROOT,
    PROJECT_ROOT,
    TRAINING_ROOT,
    resolve_ketos_executable,
    resolve_kraken_executable,
)

DEFAULT_GT_PATH = GROUND_TRUTH_TEXT_ROOT / "rukopis1" / "rukopis1_0001.gt.txt"
DEFAULT_IMAGE_PATH = (
    GENERATED_ROOT
    / "rukopis1"
    / "pages"
    / "page_0001"
    / "lines"
    / "page_0001_0001.png"
)
DEFAULT_OUTPUT_ROOT = TRAINING_ROOT / "single-line-smoke-test"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Runs a tiny Kraken/Ketos smoke test by training on a single image-text pair, "
            "then evaluating OCR on that same line."
        )
    )
    parser.add_argument("--image", default=str(DEFAULT_IMAGE_PATH))
    parser.add_argument("--gt", default=str(DEFAULT_GT_PATH))
    parser.add_argument("--output-root", default=str(DEFAULT_OUTPUT_ROOT))
    parser.add_argument("--epochs", type=int, default=20)
    parser.add_argument("--learning-rate", type=float, default=0.001)
    parser.add_argument("--device", default="cpu", help="Ketos device, e.g. cpu or cuda:0.")
    parser.add_argument(
        "--clean",
        action="store_true",
        help="Delete any previous single-line smoke-test directory before starting.",
    )
    return parser.parse_args()


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8").strip()


def ensure_pair_exists(image_path: Path, gt_path: Path) -> None:
    if not image_path.exists():
        raise FileNotFoundError(f"Image not found: {image_path}")
    if not gt_path.exists():
        raise FileNotFoundError(f"GT text not found: {gt_path}")
    if read_text(gt_path) == "":
        raise ValueError(f"GT text file is empty: {gt_path}")


def prepare_experiment_workspace(output_root: Path, clean: bool) -> tuple[Path, Path, Path, Path]:
    if clean and output_root.exists():
        shutil.rmtree(output_root)

    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    run_dir = output_root / timestamp
    train_dir = run_dir / "dataset" / "train"
    eval_dir = run_dir / "dataset" / "eval"
    model_dir = run_dir / "model"

    train_dir.mkdir(parents=True, exist_ok=True)
    eval_dir.mkdir(parents=True, exist_ok=True)
    model_dir.mkdir(parents=True, exist_ok=True)

    return run_dir, train_dir, eval_dir, model_dir


def build_pagexml(image_filename: str, width: int, height: int, text: str) -> str:
    namespace = "http://schema.primaresearch.org/PAGE/gts/pagecontent/2019-07-15"
    ET.register_namespace("", namespace)

    max_x = max(1, width - 1)
    max_y = max(1, height - 1)
    points = f"0,0 {max_x},0 {max_x},{max_y} 0,{max_y}"
    baseline_y = max(1, min(max_y, int(height * 0.7)))
    baseline_points = f"0,{baseline_y} {max_x},{baseline_y}"

    pc_gts = ET.Element(f"{{{namespace}}}PcGts")
    metadata = ET.SubElement(pc_gts, f"{{{namespace}}}Metadata")
    creator = ET.SubElement(metadata, f"{{{namespace}}}Creator")
    creator.text = "Bosancica OCR single-line smoke test"

    page = ET.SubElement(
        pc_gts,
        f"{{{namespace}}}Page",
        {
            "imageFilename": image_filename,
            "imageWidth": str(width),
            "imageHeight": str(height),
        },
    )
    region = ET.SubElement(page, f"{{{namespace}}}TextRegion", {"id": "r1"})
    ET.SubElement(region, f"{{{namespace}}}Coords", {"points": points})
    line = ET.SubElement(region, f"{{{namespace}}}TextLine", {"id": "l1"})
    ET.SubElement(line, f"{{{namespace}}}Coords", {"points": points})
    ET.SubElement(line, f"{{{namespace}}}Baseline", {"points": baseline_points})
    text_equiv = ET.SubElement(line, f"{{{namespace}}}TextEquiv")
    unicode_node = ET.SubElement(text_equiv, f"{{{namespace}}}Unicode")
    unicode_node.text = text

    return ET.tostring(pc_gts, encoding="unicode")


def prepare_pagexml_sample(image_path: Path, gt_path: Path, target_dir: Path, stem: str) -> tuple[Path, Path]:
    image_target = target_dir / f"{stem}{image_path.suffix.lower()}"
    shutil.copy2(image_path, image_target)

    with Image.open(image_target) as image:
        width, height = image.size
    xml_target = target_dir / f"{stem}.xml"
    xml_target.write_text(
        build_pagexml(
            image_filename=image_target.name,
            width=width,
            height=height,
            text=read_text(gt_path),
        ),
        encoding="utf-8",
    )

    return image_target, xml_target


def write_manifest(manifest_path: Path, image_paths: list[Path]) -> None:
    manifest_path.write_text(
        "\n".join(str(path.resolve()) for path in image_paths) + "\n",
        encoding="utf-8",
    )


def run_command(
    command: list[str],
    cwd: Path,
    env_overrides: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    print(" ".join(command))
    env = os.environ.copy()
    env.setdefault("PYTHONUTF8", "1")
    env.setdefault("PYTHONIOENCODING", "utf-8")
    if env_overrides:
        env.update(env_overrides)
    return subprocess.run(
        command,
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )


def locate_trained_model(model_dir: Path) -> Path:
    preferred_names = [
        "best.mlmodel",
        "last.mlmodel",
        "best.safetensors",
        "last.safetensors",
    ]

    for preferred_name in preferred_names:
        matches = sorted(model_dir.rglob(preferred_name))
        if matches:
            return matches[0]

    generic_matches = sorted(model_dir.rglob("*.mlmodel")) + sorted(model_dir.rglob("*.safetensors"))
    if generic_matches:
        return generic_matches[0]

    raise FileNotFoundError(f"No trained model artifact found under: {model_dir}")


def run_training(
    train_xml: Path,
    eval_manifest: Path,
    model_dir: Path,
    epochs: int,
    learning_rate: float,
    device: str,
) -> subprocess.CompletedProcess[str]:
    ketos = str(resolve_ketos_executable())
    command = [
        ketos,
        "-d",
        device,
        "--workers",
        "0",
        "--threads",
        "1",
        "train",
        "-f",
        "page",
        "-o",
        str(model_dir),
        "-q",
        "fixed",
        "-N",
        str(epochs),
        "-B",
        "1",
        "-F",
        "1",
        "-r",
        str(learning_rate),
        "-e",
        str(eval_manifest),
        str(train_xml),
    ]
    return run_command(command, PROJECT_ROOT)


def run_ocr(model_path: Path, image_path: Path, output_dir: Path) -> tuple[str, Path]:
    kraken = str(resolve_kraken_executable())
    output_path = output_dir / "ocr_prediction.txt"
    command = [
        kraken,
        "-i",
        str(image_path),
        str(output_path),
        "ocr",
        "-m",
        str(model_path),
        "-s",
    ]
    run_command(command, PROJECT_ROOT)
    return output_path.read_text(encoding="utf-8").strip(), output_path


def run_ketos_test(model_path: Path, eval_xml: Path, device: str) -> subprocess.CompletedProcess[str]:
    ketos = str(resolve_ketos_executable())
    command = [
        ketos,
        "-d",
        device,
        "--workers",
        "0",
        "--threads",
        "1",
        "test",
        "-f",
        "page",
        "-m",
        str(model_path),
        str(eval_xml),
    ]
    return run_command(command, PROJECT_ROOT)


def edit_distance(source: list[str], target: list[str]) -> int:
    if not source:
        return len(target)
    if not target:
        return len(source)

    previous = list(range(len(target) + 1))

    for i, source_value in enumerate(source, start=1):
        current = [i]
        for j, target_value in enumerate(target, start=1):
            substitution_cost = 0 if source_value == target_value else 1
            current.append(
                min(
                    previous[j] + 1,
                    current[j - 1] + 1,
                    previous[j - 1] + substitution_cost,
                )
            )
        previous = current

    return previous[-1]


def compute_metrics(ground_truth: str, prediction: str) -> dict[str, float | int]:
    char_distance = edit_distance(list(ground_truth), list(prediction))
    word_distance = edit_distance(ground_truth.split(), prediction.split())

    char_count = max(1, len(ground_truth))
    word_count = max(1, len(ground_truth.split()))

    return {
        "char_distance": char_distance,
        "word_distance": word_distance,
        "cer": char_distance / char_count,
        "wer": word_distance / word_count,
    }


def main() -> None:
    args = parse_args()

    image_path = Path(args.image).expanduser().resolve()
    gt_path = Path(args.gt).expanduser().resolve()
    output_root = Path(args.output_root).expanduser().resolve()

    ensure_pair_exists(image_path, gt_path)

    run_dir, train_dir, eval_dir, model_dir = prepare_experiment_workspace(output_root, args.clean)

    train_image, train_xml = prepare_pagexml_sample(image_path, gt_path, train_dir, "sample_train")
    eval_image, eval_xml = prepare_pagexml_sample(image_path, gt_path, eval_dir, "sample_eval")

    eval_manifest = run_dir / "eval_manifest.txt"
    write_manifest(eval_manifest, [eval_xml])

    training_result = run_training(
        train_xml=train_xml,
        eval_manifest=eval_manifest,
        model_dir=model_dir,
        epochs=args.epochs,
        learning_rate=args.learning_rate,
        device=args.device,
    )

    trained_model = locate_trained_model(model_dir)
    predicted_text, prediction_output_file = run_ocr(trained_model, image_path, run_dir)
    ketos_test_result = run_ketos_test(trained_model, eval_xml, args.device)

    ground_truth = read_text(gt_path)
    metrics = compute_metrics(ground_truth, predicted_text)

    report = {
        "experiment_type": "single-line-smoke-test",
        "warning": (
            "This experiment trains and evaluates on one duplicated sample only. "
            "It is useful for pipeline verification, not for measuring real OCR quality."
        ),
        "input_image": str(image_path),
        "ground_truth_file": str(gt_path),
        "train_xml": str(train_xml),
        "evaluation_xml": str(eval_xml),
        "ground_truth_text": ground_truth,
        "predicted_text": predicted_text,
        "ocr_prediction_file": str(prediction_output_file),
        "trained_model": str(trained_model),
        "training_run_dir": str(run_dir),
        "epochs": args.epochs,
        "learning_rate": args.learning_rate,
        "device": args.device,
        "metrics": metrics,
        "ketos_train_stdout": training_result.stdout,
        "ketos_train_stderr": training_result.stderr,
        "ketos_test_stdout": ketos_test_result.stdout,
        "ketos_test_stderr": ketos_test_result.stderr,
    }

    report_path = run_dir / "report.json"
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    print("\n========== SINGLE-LINE SMOKE TEST RESULT ==========")
    print(f"Image: {image_path}")
    print(f"GT: {gt_path}")
    print(f"Predicted: {predicted_text}")
    print(f"CER: {metrics['cer']:.4f}")
    print(f"WER: {metrics['wer']:.4f}")
    print(f"Model: {trained_model}")
    print(f"Report: {report_path}")


if __name__ == "__main__":
    main()
