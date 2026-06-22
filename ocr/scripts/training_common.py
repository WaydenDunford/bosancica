from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree as ET

from PIL import Image

from common import PROJECT_ROOT, resolve_ketos_executable, resolve_kraken_executable

PAGE_NAMESPACE = "http://schema.primaresearch.org/PAGE/gts/pagecontent/2019-07-15"


@dataclass
class OCRSample:
    image_path: Path
    gt_path: Path
    text: str
    xml_path: Path


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8").strip()


def collect_non_empty_gt_lines(gt_root: Path) -> list[tuple[Path, str]]:
    lines: list[tuple[Path, str]] = []
    for gt_path in sorted(gt_root.rglob("*.gt.txt")):
        text = read_text(gt_path)
        if text:
            lines.append((gt_path, text))
    return lines


def build_pagexml(
    image_filename: str,
    width: int,
    height: int,
    text: str,
    line_box: tuple[int, int, int, int] | None = None,
    baseline_y: int | None = None,
) -> str:
    ET.register_namespace("", PAGE_NAMESPACE)

    max_x = max(1, width - 1)
    max_y = max(1, height - 1)

    if line_box is None:
        line_box = (0, 0, max_x, max_y)

    x1, y1, x2, y2 = line_box
    x1 = max(0, min(max_x, x1))
    y1 = max(0, min(max_y, y1))
    x2 = max(x1 + 1, min(max_x, x2))
    y2 = max(y1 + 1, min(max_y, y2))

    region_points = f"0,0 {max_x},0 {max_x},{max_y} 0,{max_y}"
    line_points = f"{x1},{y1} {x2},{y1} {x2},{y2} {x1},{y2}"

    if baseline_y is None:
        baseline_y = int((y1 + y2) * 0.5)
    baseline_y = max(1, min(max_y, baseline_y))
    baseline_points = f"{x1},{baseline_y} {x2},{baseline_y}"

    pc_gts = ET.Element(f"{{{PAGE_NAMESPACE}}}PcGts")
    metadata = ET.SubElement(pc_gts, f"{{{PAGE_NAMESPACE}}}Metadata")
    creator = ET.SubElement(metadata, f"{{{PAGE_NAMESPACE}}}Creator")
    creator.text = "Bosancica OCR training helper"

    page = ET.SubElement(
        pc_gts,
        f"{{{PAGE_NAMESPACE}}}Page",
        {
            "imageFilename": image_filename,
            "imageWidth": str(width),
            "imageHeight": str(height),
        },
    )
    region = ET.SubElement(page, f"{{{PAGE_NAMESPACE}}}TextRegion", {"id": "r1"})
    ET.SubElement(region, f"{{{PAGE_NAMESPACE}}}Coords", {"points": region_points})
    line = ET.SubElement(region, f"{{{PAGE_NAMESPACE}}}TextLine", {"id": "l1"})
    ET.SubElement(line, f"{{{PAGE_NAMESPACE}}}Coords", {"points": line_points})
    ET.SubElement(line, f"{{{PAGE_NAMESPACE}}}Baseline", {"points": baseline_points})
    text_equiv = ET.SubElement(line, f"{{{PAGE_NAMESPACE}}}TextEquiv")
    unicode_node = ET.SubElement(text_equiv, f"{{{PAGE_NAMESPACE}}}Unicode")
    unicode_node.text = text

    return ET.tostring(pc_gts, encoding="unicode")


def write_pagexml_sample(
    image_path: Path,
    text: str,
    target_dir: Path,
    stem: str,
    line_box: tuple[int, int, int, int] | None = None,
    baseline_y: int | None = None,
) -> OCRSample:
    image_target = target_dir / f"{stem}{image_path.suffix.lower()}"
    shutil.copy2(image_path, image_target)

    with Image.open(image_target) as image:
        width, height = image.size

    gt_target = target_dir / f"{stem}.gt.txt"
    gt_target.write_text(text, encoding="utf-8")

    xml_target = target_dir / f"{stem}.xml"
    xml_target.write_text(
        build_pagexml(
            image_filename=image_target.name,
            width=width,
            height=height,
            text=text,
            line_box=line_box,
            baseline_y=baseline_y,
        ),
        encoding="utf-8",
    )

    return OCRSample(
        image_path=image_target,
        gt_path=gt_target,
        text=text,
        xml_path=xml_target,
    )


def write_manifest(manifest_path: Path, entries: list[Path]) -> None:
    manifest_path.write_text(
        "\n".join(str(entry.resolve()) for entry in entries) + "\n",
        encoding="utf-8",
    )


def run_command(
    command: list[str],
    cwd: Path = PROJECT_ROOT,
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


def run_ketos_train(
    training_manifest: Path,
    evaluation_manifest: Path,
    model_dir: Path,
    epochs: int,
    learning_rate: float,
    device: str,
    load_model: Path | None = None,
    resize_mode: str | None = None,
    batch_size: int = 1,
    save_frequency: float = 1.0,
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
        str(batch_size),
        "-F",
        str(save_frequency),
        "-r",
        str(learning_rate),
        "-t",
        str(training_manifest),
        "-e",
        str(evaluation_manifest),
    ]

    if load_model is not None:
        command.extend(["-i", str(load_model)])
    if resize_mode is not None:
        command.extend(["--resize", resize_mode])

    return run_command(command)


def run_ketos_test(
    model_path: Path,
    evaluation_manifest: Path,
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
        "test",
        "-f",
        "page",
        "-m",
        str(model_path),
        "-e",
        str(evaluation_manifest),
    ]
    return run_command(command)


def run_ocr(
    model_path: Path,
    image_path: Path,
    output_dir: Path,
    prediction_name: str,
) -> tuple[str, Path]:
    kraken = str(resolve_kraken_executable())
    output_path = output_dir / prediction_name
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
    run_command(command)
    return output_path.read_text(encoding="utf-8").strip(), output_path


def edit_distance(source: list[str], target: list[str]) -> int:
    if not source:
        return len(target)
    if not target:
        return len(source)

    previous = list(range(len(target) + 1))

    for index, source_value in enumerate(source, start=1):
        current = [index]
        for target_index, target_value in enumerate(target, start=1):
            substitution_cost = 0 if source_value == target_value else 1
            current.append(
                min(
                    previous[target_index] + 1,
                    current[target_index - 1] + 1,
                    previous[target_index - 1] + substitution_cost,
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
        "char_count": char_count,
        "word_count": word_count,
        "cer": char_distance / char_count,
        "wer": word_distance / word_count,
    }


def aggregate_metrics(sample_metrics: list[dict[str, float | int]]) -> dict[str, float | int]:
    total_char_distance = sum(int(item["char_distance"]) for item in sample_metrics)
    total_word_distance = sum(int(item["word_distance"]) for item in sample_metrics)
    total_char_count = max(1, sum(int(item["char_count"]) for item in sample_metrics))
    total_word_count = max(1, sum(int(item["word_count"]) for item in sample_metrics))

    return {
        "char_distance": total_char_distance,
        "word_distance": total_word_distance,
        "char_count": total_char_count,
        "word_count": total_word_count,
        "cer": total_char_distance / total_char_count,
        "wer": total_word_distance / total_word_count,
    }
