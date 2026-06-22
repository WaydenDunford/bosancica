from __future__ import annotations

import argparse
import json
import shutil
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from common import GENERATED_ROOT, TRAINING_ROOT
from generate_synthetic_font_dataset import (
    DEFAULT_GT_ROOT,
    DEFAULT_OUTPUT_ROOT as DEFAULT_SYNTHETIC_OUTPUT_ROOT,
    GeneratedDataset,
    SyntheticDatasetConfig,
    build_font_run_label,
    generate_dataset,
    resolve_font_paths,
)
from training_common import (
    OCRSample,
    aggregate_metrics,
    compute_metrics,
    locate_trained_model,
    read_text,
    run_ketos_test,
    run_ketos_train,
    run_ocr,
    write_manifest,
    write_pagexml_sample,
)

DEFAULT_REAL_GT = DEFAULT_GT_ROOT / "rukopis1" / "rukopis1_0001.gt.txt"
DEFAULT_REAL_IMAGE = (
    GENERATED_ROOT
    / "rukopis1"
    / "pages"
    / "page_0001"
    / "lines"
    / "page_0001_0001.png"
)
DEFAULT_RUN_ROOT = TRAINING_ROOT / "font-pretrain-comparison"


@dataclass
class EvaluationResult:
    name: str
    model_path: Path
    prediction_dir: Path
    per_sample: list[dict[str, object]]
    aggregate: dict[str, float | int]
    ketos_test_stdout: str
    ketos_test_stderr: str


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Compares Kraken OCR training from scratch against synthetic Bosancica pretraining "
            "followed by fine-tuning on real line-image pairs."
        )
    )
    parser.add_argument(
        "--font",
        action="append",
        help=(
            "Path to a Bosancica-compatible .ttf/.otf font file. "
            "Repeat to mix multiple fonts. If omitted, all fonts in ocr/fonts are used."
        ),
    )
    parser.add_argument("--gt-root", default=str(DEFAULT_GT_ROOT))
    parser.add_argument("--corpus-file", help="Optional UTF-8 file with one training line per row.")
    parser.add_argument("--synthetic-output-root", default=str(DEFAULT_SYNTHETIC_OUTPUT_ROOT))
    parser.add_argument("--run-root", default=str(DEFAULT_RUN_ROOT))
    parser.add_argument("--real-image", action="append")
    parser.add_argument("--real-gt", action="append")
    parser.add_argument("--synthetic-train-samples", type=int, default=48)
    parser.add_argument("--synthetic-eval-samples", type=int, default=8)
    parser.add_argument("--pretrain-epochs", type=int, default=6)
    parser.add_argument("--scratch-epochs", type=int, default=20)
    parser.add_argument("--finetune-epochs", type=int, default=10)
    parser.add_argument("--learning-rate", type=float, default=0.001)
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--clean", action="store_true")
    return parser.parse_args()


def resolve_real_pairs(args: argparse.Namespace) -> list[tuple[Path, Path]]:
    image_paths = [Path(item).expanduser().resolve() for item in (args.real_image or [str(DEFAULT_REAL_IMAGE)])]
    gt_paths = [Path(item).expanduser().resolve() for item in (args.real_gt or [str(DEFAULT_REAL_GT)])]

    if len(image_paths) != len(gt_paths):
        raise ValueError("--real-image and --real-gt must contain the same number of entries.")

    pairs: list[tuple[Path, Path]] = []
    for image_path, gt_path in zip(image_paths, gt_paths):
        if not image_path.exists():
            raise FileNotFoundError(f"Real image not found: {image_path}")
        if not gt_path.exists():
            raise FileNotFoundError(f"Real GT not found: {gt_path}")
        if read_text(gt_path) == "":
            raise ValueError(f"Real GT is empty: {gt_path}")
        pairs.append((image_path, gt_path))
    return pairs


def create_run_dirs(run_root: Path, clean: bool, run_label: str) -> dict[str, Path]:
    if clean and run_root.exists():
        shutil.rmtree(run_root)

    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    run_dir = run_root / f"{timestamp}_{run_label}"
    paths = {
        "run_dir": run_dir,
        "real_train": run_dir / "real" / "train",
        "real_eval": run_dir / "real" / "eval",
        "scratch_model": run_dir / "models" / "scratch",
        "pretrain_model": run_dir / "models" / "pretrained",
        "finetune_model": run_dir / "models" / "finetuned",
        "scratch_predictions": run_dir / "predictions" / "scratch",
        "pretrained_predictions": run_dir / "predictions" / "pretrained",
        "finetuned_predictions": run_dir / "predictions" / "finetuned",
    }

    for path in paths.values():
        path.mkdir(parents=True, exist_ok=True)

    return paths


def prepare_real_dataset(real_pairs: list[tuple[Path, Path]], target_dir: Path, prefix: str) -> list[OCRSample]:
    samples: list[OCRSample] = []
    for index, (image_path, gt_path) in enumerate(real_pairs, start=1):
        stem = f"{prefix}_{index:04d}"
        samples.append(
            write_pagexml_sample(
                image_path=image_path,
                text=read_text(gt_path),
                target_dir=target_dir,
                stem=stem,
            )
        )
    return samples


def evaluate_model(
    name: str,
    model_path: Path,
    eval_samples: list[OCRSample],
    prediction_dir: Path,
    eval_manifest: Path,
    device: str,
) -> EvaluationResult:
    per_sample: list[dict[str, object]] = []

    for index, sample in enumerate(eval_samples, start=1):
        prediction_name = f"{name}_{index:04d}.txt"
        prediction_text, prediction_path = run_ocr(
            model_path=model_path,
            image_path=sample.image_path,
            output_dir=prediction_dir,
            prediction_name=prediction_name,
        )
        metrics = compute_metrics(sample.text, prediction_text)
        per_sample.append(
            {
                "image_path": str(sample.image_path),
                "gt_path": str(sample.gt_path),
                "xml_path": str(sample.xml_path),
                "ground_truth_text": sample.text,
                "predicted_text": prediction_text,
                "prediction_file": str(prediction_path),
                "metrics": metrics,
            }
        )

    aggregate = aggregate_metrics([item["metrics"] for item in per_sample])
    ketos_test = run_ketos_test(
        model_path=model_path,
        evaluation_manifest=eval_manifest,
        device=device,
    )

    return EvaluationResult(
        name=name,
        model_path=model_path,
        prediction_dir=prediction_dir,
        per_sample=per_sample,
        aggregate=aggregate,
        ketos_test_stdout=ketos_test.stdout,
        ketos_test_stderr=ketos_test.stderr,
    )


def serialize_evaluation_result(result: EvaluationResult) -> dict[str, object]:
    return {
        "name": result.name,
        "model_path": str(result.model_path),
        "prediction_dir": str(result.prediction_dir),
        "per_sample": result.per_sample,
        "aggregate": result.aggregate,
        "ketos_test_stdout": result.ketos_test_stdout,
        "ketos_test_stderr": result.ketos_test_stderr,
    }


def main() -> None:
    args = parse_args()
    font_paths = resolve_font_paths(args.font)
    font_run_label = build_font_run_label(font_paths)
    real_pairs = resolve_real_pairs(args)
    run_paths = create_run_dirs(Path(args.run_root).expanduser().resolve(), args.clean, font_run_label)

    synthetic_dataset = generate_dataset(
        SyntheticDatasetConfig(
            font_paths=font_paths,
            output_root=Path(args.synthetic_output_root).expanduser().resolve(),
            gt_root=Path(args.gt_root).expanduser().resolve(),
            corpus_file=Path(args.corpus_file).expanduser().resolve() if args.corpus_file else None,
            train_samples=args.synthetic_train_samples,
            eval_samples=args.synthetic_eval_samples,
            min_font_size=44,
            max_font_size=72,
            width=768,
            height=128,
            padding_x=32,
            padding_y=24,
            blur_max=0.65,
            noise_pixels=180,
            seed=args.seed,
            clean=False,
        )
    )

    real_train_samples = prepare_real_dataset(real_pairs, run_paths["real_train"], "real_train")
    real_eval_samples = prepare_real_dataset(real_pairs, run_paths["real_eval"], "real_eval")

    real_train_manifest = run_paths["run_dir"] / "real_train_manifest.txt"
    real_eval_manifest = run_paths["run_dir"] / "real_eval_manifest.txt"
    write_manifest(real_train_manifest, [sample.xml_path for sample in real_train_samples])
    write_manifest(real_eval_manifest, [sample.xml_path for sample in real_eval_samples])

    scratch_train = run_ketos_train(
        training_manifest=real_train_manifest,
        evaluation_manifest=real_eval_manifest,
        model_dir=run_paths["scratch_model"],
        epochs=args.scratch_epochs,
        learning_rate=args.learning_rate,
        device=args.device,
    )
    scratch_model = locate_trained_model(run_paths["scratch_model"])

    pretrain_train = run_ketos_train(
        training_manifest=synthetic_dataset.train_manifest,
        evaluation_manifest=synthetic_dataset.eval_manifest,
        model_dir=run_paths["pretrain_model"],
        epochs=args.pretrain_epochs,
        learning_rate=args.learning_rate,
        device=args.device,
    )
    pretrained_model = locate_trained_model(run_paths["pretrain_model"])

    finetune_train = run_ketos_train(
        training_manifest=real_train_manifest,
        evaluation_manifest=real_eval_manifest,
        model_dir=run_paths["finetune_model"],
        epochs=args.finetune_epochs,
        learning_rate=args.learning_rate,
        device=args.device,
        load_model=pretrained_model,
        resize_mode="union",
    )
    finetuned_model = locate_trained_model(run_paths["finetune_model"])

    scratch_eval = evaluate_model(
        name="scratch",
        model_path=scratch_model,
        eval_samples=real_eval_samples,
        prediction_dir=run_paths["scratch_predictions"],
        eval_manifest=real_eval_manifest,
        device=args.device,
    )
    pretrained_eval = evaluate_model(
        name="pretrained",
        model_path=pretrained_model,
        eval_samples=real_eval_samples,
        prediction_dir=run_paths["pretrained_predictions"],
        eval_manifest=real_eval_manifest,
        device=args.device,
    )
    finetuned_eval = evaluate_model(
        name="finetuned",
        model_path=finetuned_model,
        eval_samples=real_eval_samples,
        prediction_dir=run_paths["finetuned_predictions"],
        eval_manifest=real_eval_manifest,
        device=args.device,
    )

    report = {
        "warning": (
            "This comparison currently reuses the same real line-image pairs for training and evaluation. "
            "With only one annotated real sample in the repository, this is a pipeline check, not a valid "
            "generalization benchmark."
        ),
        "font_paths": [str(path) for path in font_paths],
        "font_count": len(font_paths),
        "font_run_label": font_run_label,
        "synthetic_dataset_root": str(synthetic_dataset.root_dir),
        "synthetic_metadata": str(synthetic_dataset.metadata_path),
        "real_sample_count": len(real_pairs),
        "real_pairs": [
            {"image_path": str(image_path), "gt_path": str(gt_path)}
            for image_path, gt_path in real_pairs
        ],
        "training": {
            "scratch": {
                "model_dir": str(run_paths["scratch_model"]),
                "model_path": str(scratch_model),
                "stdout": scratch_train.stdout,
                "stderr": scratch_train.stderr,
            },
            "pretrain": {
                "model_dir": str(run_paths["pretrain_model"]),
                "model_path": str(pretrained_model),
                "stdout": pretrain_train.stdout,
                "stderr": pretrain_train.stderr,
            },
            "finetune": {
                "model_dir": str(run_paths["finetune_model"]),
                "model_path": str(finetuned_model),
                "stdout": finetune_train.stdout,
                "stderr": finetune_train.stderr,
            },
        },
        "evaluation": {
            "scratch": serialize_evaluation_result(scratch_eval),
            "pretrained_only": serialize_evaluation_result(pretrained_eval),
            "pretrained_finetuned": serialize_evaluation_result(finetuned_eval),
        },
    }

    report_path = run_paths["run_dir"] / "comparison_report.json"
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    print("\n========== FONT PRETRAIN COMPARISON ==========")
    print(f"Fonts: {len(font_paths)} ({font_run_label})")
    print(f"Synthetic dataset: {synthetic_dataset.root_dir}")
    print(f"Scratch CER/WER: {scratch_eval.aggregate['cer']:.4f} / {scratch_eval.aggregate['wer']:.4f}")
    print(
        "Pretrained-only CER/WER: "
        f"{pretrained_eval.aggregate['cer']:.4f} / {pretrained_eval.aggregate['wer']:.4f}"
    )
    print(
        "Pretrained+finetuned CER/WER: "
        f"{finetuned_eval.aggregate['cer']:.4f} / {finetuned_eval.aggregate['wer']:.4f}"
    )
    print(f"Report: {report_path}")


if __name__ == "__main__":
    main()
