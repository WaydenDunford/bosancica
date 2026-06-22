from __future__ import annotations

import argparse
import json
import random
import shutil
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from common import FONTS_ROOT, GROUND_TRUTH_TEXT_ROOT, SYNTHETIC_DATASETS_ROOT
from training_common import build_pagexml, collect_non_empty_gt_lines, write_manifest

DEFAULT_GT_ROOT = GROUND_TRUTH_TEXT_ROOT
DEFAULT_OUTPUT_ROOT = SYNTHETIC_DATASETS_ROOT
DEFAULT_FONT_ROOT = FONTS_ROOT


@dataclass
class SyntheticDatasetConfig:
    font_paths: list[Path]
    output_root: Path
    gt_root: Path
    corpus_file: Path | None
    train_samples: int
    eval_samples: int
    min_font_size: int
    max_font_size: int
    width: int
    height: int
    padding_x: int
    padding_y: int
    blur_max: float
    noise_pixels: int
    seed: int
    clean: bool


@dataclass
class GeneratedDataset:
    root_dir: Path
    train_dir: Path
    eval_dir: Path
    train_manifest: Path
    eval_manifest: Path
    metadata_path: Path


def serialize_config(config: SyntheticDatasetConfig) -> dict[str, object]:
    return {
        "font_paths": [str(path) for path in config.font_paths],
        "output_root": str(config.output_root),
        "gt_root": str(config.gt_root),
        "corpus_file": str(config.corpus_file) if config.corpus_file is not None else None,
        "train_samples": config.train_samples,
        "eval_samples": config.eval_samples,
        "min_font_size": config.min_font_size,
        "max_font_size": config.max_font_size,
        "width": config.width,
        "height": config.height,
        "padding_x": config.padding_x,
        "padding_y": config.padding_y,
        "blur_max": config.blur_max,
        "noise_pixels": config.noise_pixels,
        "seed": config.seed,
        "clean": config.clean,
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generates a synthetic OCR dataset from Bosancica fonts and a line-text corpus."
    )
    parser.add_argument(
        "--font",
        action="append",
        help=(
            "Path to a Bosancica-compatible .ttf or .otf font file. "
            "Repeat this flag to mix multiple fonts. If omitted, all fonts in ocr/fonts are used."
        ),
    )
    parser.add_argument("--gt-root", default=str(DEFAULT_GT_ROOT))
    parser.add_argument("--corpus-file", help="Optional UTF-8 file with one training line per row.")
    parser.add_argument("--output-root", default=str(DEFAULT_OUTPUT_ROOT))
    parser.add_argument("--train-samples", type=int, default=64)
    parser.add_argument("--eval-samples", type=int, default=8)
    parser.add_argument("--min-font-size", type=int, default=44)
    parser.add_argument("--max-font-size", type=int, default=72)
    parser.add_argument("--width", type=int, default=768)
    parser.add_argument("--height", type=int, default=128)
    parser.add_argument("--padding-x", type=int, default=32)
    parser.add_argument("--padding-y", type=int, default=24)
    parser.add_argument("--blur-max", type=float, default=0.65)
    parser.add_argument("--noise-pixels", type=int, default=180)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--clean", action="store_true")
    return parser.parse_args()


def resolve_font_paths(font_args: list[str] | None) -> list[Path]:
    if font_args:
        resolved_paths: list[Path] = []
        seen: set[Path] = set()
        for font_arg in font_args:
            font_path = Path(font_arg).expanduser().resolve()
            if not font_path.exists():
                raise FileNotFoundError(f"Font file not found: {font_path}")
            if font_path in seen:
                continue
            seen.add(font_path)
            resolved_paths.append(font_path)
        if not resolved_paths:
            raise FileNotFoundError("No valid fonts were supplied via --font.")
        return resolved_paths

    candidates: list[Path] = []
    if DEFAULT_FONT_ROOT.exists():
        for pattern in ("*.ttf", "*.otf"):
            candidates.extend(sorted(DEFAULT_FONT_ROOT.glob(pattern)))

    if candidates:
        return [path.resolve() for path in candidates]

    raise FileNotFoundError(
        "No font files were provided and ocr/fonts is empty. Add Bosancica .ttf/.otf files "
        "to ocr/fonts or pass one or more --font <path> values."
    )


def resolve_font_path(font_arg: str | None) -> Path:
    font_args = [font_arg] if font_arg else None
    return resolve_font_paths(font_args)[0]


def build_font_run_label(font_paths: list[Path]) -> str:
    if len(font_paths) == 1:
        return font_paths[0].stem
    return f"multi-font-{len(font_paths)}"


def collect_corpus_lines(gt_root: Path, corpus_file: Path | None) -> list[str]:
    lines = [text for _, text in collect_non_empty_gt_lines(gt_root)]

    if corpus_file is not None:
        for raw_line in corpus_file.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if line:
                lines.append(line)

    deduplicated: list[str] = []
    seen: set[str] = set()
    for line in lines:
        normalized = " ".join(line.split())
        if normalized and normalized not in seen:
            seen.add(normalized)
            deduplicated.append(normalized)

    if not deduplicated:
        raise ValueError("No non-empty corpus lines found for synthetic dataset generation.")

    return deduplicated


def fit_font_to_text(
    text: str,
    font_path: Path,
    width: int,
    height: int,
    min_font_size: int,
    max_font_size: int,
    padding_x: int,
    padding_y: int,
) -> tuple[ImageFont.FreeTypeFont, tuple[int, int, int, int]]:
    scratch_image = Image.new("L", (width, height), color=255)
    scratch_draw = ImageDraw.Draw(scratch_image)

    for font_size in range(max_font_size, min_font_size - 1, -1):
        font = ImageFont.truetype(str(font_path), font_size)
        bbox = scratch_draw.textbbox((0, 0), text, font=font)
        text_width = bbox[2] - bbox[0]
        text_height = bbox[3] - bbox[1]
        if text_width <= width - (padding_x * 2) and text_height <= height - (padding_y * 2):
            return font, bbox

    raise ValueError(
        f"Text does not fit into {width}x{height} even at font size {min_font_size}: {text}"
    )


def add_noise(image: Image.Image, noise_pixels: int, rng: random.Random) -> None:
    if noise_pixels <= 0:
        return

    pixels = image.load()
    width, height = image.size
    for _ in range(noise_pixels):
        x = rng.randrange(width)
        y = rng.randrange(height)
        pixels[x, y] = rng.randint(0, 200)


def render_synthetic_line(
    text: str,
    font_path: Path,
    width: int,
    height: int,
    min_font_size: int,
    max_font_size: int,
    padding_x: int,
    padding_y: int,
    blur_max: float,
    noise_pixels: int,
    rng: random.Random,
) -> tuple[Image.Image, tuple[int, int, int, int], int, dict[str, int | float | str]]:
    font, bbox = fit_font_to_text(
        text=text,
        font_path=font_path,
        width=width,
        height=height,
        min_font_size=min_font_size,
        max_font_size=max_font_size,
        padding_x=padding_x,
        padding_y=padding_y,
    )

    image = Image.new("L", (width, height), color=rng.randint(244, 255))
    draw = ImageDraw.Draw(image)

    text_width = bbox[2] - bbox[0]
    text_height = bbox[3] - bbox[1]
    max_left = max(padding_x, width - padding_x - text_width)
    max_top = max(padding_y, height - padding_y - text_height)
    left = rng.randint(padding_x, max_left)
    top = rng.randint(padding_y, max_top)
    anchor_x = left - bbox[0]
    anchor_y = top - bbox[1]
    ink = rng.randint(0, 48)
    draw.text((anchor_x, anchor_y), text, font=font, fill=ink)

    blur_radius = rng.uniform(0.0, blur_max)
    if blur_radius >= 0.05:
        image = image.filter(ImageFilter.GaussianBlur(radius=blur_radius))

    add_noise(image, noise_pixels, rng)

    ascent, _ = font.getmetrics()
    baseline_y = max(1, min(height - 1, anchor_y + ascent))
    line_box = (
        max(0, left - 6),
        max(0, top - 6),
        min(width - 1, left + text_width + 6),
        min(height - 1, top + text_height + 6),
    )

    return image, line_box, baseline_y, {
        "font_path": str(font_path),
        "font_name": font_path.stem,
        "font_size": font.size,
        "left": left,
        "top": top,
        "blur_radius": round(blur_radius, 4),
        "ink": ink,
    }


def render_synthetic_line_from_pool(
    text: str,
    font_paths: list[Path],
    sample_index: int,
    width: int,
    height: int,
    min_font_size: int,
    max_font_size: int,
    padding_x: int,
    padding_y: int,
    blur_max: float,
    noise_pixels: int,
    rng: random.Random,
) -> tuple[Image.Image, tuple[int, int, int, int], int, dict[str, int | float | str]]:
    last_error: ValueError | None = None

    for offset in range(len(font_paths)):
        font_path = font_paths[(sample_index + offset) % len(font_paths)]
        try:
            return render_synthetic_line(
                text=text,
                font_path=font_path,
                width=width,
                height=height,
                min_font_size=min_font_size,
                max_font_size=max_font_size,
                padding_x=padding_x,
                padding_y=padding_y,
                blur_max=blur_max,
                noise_pixels=noise_pixels,
                rng=rng,
            )
        except ValueError as error:
            last_error = error

    if last_error is None:
        raise ValueError("No font paths were available to render the synthetic sample.")
    raise last_error


def create_run_dirs(output_root: Path, clean: bool, run_label: str) -> tuple[Path, Path, Path]:
    if clean and output_root.exists():
        shutil.rmtree(output_root)

    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    run_dir = output_root / f"{timestamp}_{run_label}"
    train_dir = run_dir / "train"
    eval_dir = run_dir / "eval"

    train_dir.mkdir(parents=True, exist_ok=True)
    eval_dir.mkdir(parents=True, exist_ok=True)

    return run_dir, train_dir, eval_dir


def save_synthetic_sample(
    split_dir: Path,
    stem: str,
    text: str,
    image: Image.Image,
    line_box: tuple[int, int, int, int],
    baseline_y: int,
) -> Path:
    image_path = split_dir / f"{stem}.png"
    gt_path = split_dir / f"{stem}.gt.txt"
    xml_path = split_dir / f"{stem}.xml"

    image.save(image_path)
    gt_path.write_text(text, encoding="utf-8")

    width, height = image.size
    xml_path.write_text(
        build_pagexml(
            image_filename=image_path.name,
            width=width,
            height=height,
            text=text,
            line_box=line_box,
            baseline_y=baseline_y,
        ),
        encoding="utf-8",
    )

    return xml_path


def generate_dataset(config: SyntheticDatasetConfig) -> GeneratedDataset:
    font_paths = [font_path.resolve() for font_path in config.font_paths]
    gt_root = config.gt_root.resolve()
    output_root = config.output_root.resolve()
    corpus_file = config.corpus_file.resolve() if config.corpus_file is not None else None

    corpus_lines = collect_corpus_lines(gt_root=gt_root, corpus_file=corpus_file)
    run_label = build_font_run_label(font_paths)
    run_dir, train_dir, eval_dir = create_run_dirs(output_root=output_root, clean=config.clean, run_label=run_label)
    rng = random.Random(config.seed)

    metadata: dict[str, object] = {
        "font_paths": [str(path) for path in font_paths],
        "font_count": len(font_paths),
        "font_run_label": run_label,
        "gt_root": str(gt_root),
        "corpus_file": str(corpus_file) if corpus_file is not None else None,
        "corpus_line_count": len(corpus_lines),
        "train_samples": config.train_samples,
        "eval_samples": config.eval_samples,
        "seed": config.seed,
        "config": serialize_config(config),
        "splits": {"train": [], "eval": []},
    }

    train_xmls: list[Path] = []
    eval_xmls: list[Path] = []

    for split_name, split_dir, sample_count, xml_paths in (
        ("train", train_dir, config.train_samples, train_xmls),
        ("eval", eval_dir, config.eval_samples, eval_xmls),
    ):
        for sample_index in range(sample_count):
            text = corpus_lines[sample_index % len(corpus_lines)]
            image, line_box, baseline_y, sample_meta = render_synthetic_line_from_pool(
                text=text,
                font_paths=font_paths,
                sample_index=sample_index,
                width=config.width,
                height=config.height,
                min_font_size=config.min_font_size,
                max_font_size=config.max_font_size,
                padding_x=config.padding_x,
                padding_y=config.padding_y,
                blur_max=config.blur_max,
                noise_pixels=config.noise_pixels,
                rng=rng,
            )
            stem = f"{split_name}_{sample_index + 1:05d}"
            xml_path = save_synthetic_sample(
                split_dir=split_dir,
                stem=stem,
                text=text,
                image=image,
                line_box=line_box,
                baseline_y=baseline_y,
            )
            xml_paths.append(xml_path)
            metadata["splits"][split_name].append(
                {
                    "stem": stem,
                    "text": text,
                    "image_path": str((split_dir / f"{stem}.png").resolve()),
                    "xml_path": str(xml_path.resolve()),
                    **sample_meta,
                }
            )

    train_manifest = run_dir / "train_manifest.txt"
    eval_manifest = run_dir / "eval_manifest.txt"
    metadata_path = run_dir / "metadata.json"

    write_manifest(train_manifest, train_xmls)
    write_manifest(eval_manifest, eval_xmls)
    metadata_path.write_text(json.dumps(metadata, indent=2, ensure_ascii=False), encoding="utf-8")

    return GeneratedDataset(
        root_dir=run_dir,
        train_dir=train_dir,
        eval_dir=eval_dir,
        train_manifest=train_manifest,
        eval_manifest=eval_manifest,
        metadata_path=metadata_path,
    )


def main() -> None:
    args = parse_args()
    config = SyntheticDatasetConfig(
        font_paths=resolve_font_paths(args.font),
        output_root=Path(args.output_root).expanduser(),
        gt_root=Path(args.gt_root).expanduser(),
        corpus_file=Path(args.corpus_file).expanduser() if args.corpus_file else None,
        train_samples=args.train_samples,
        eval_samples=args.eval_samples,
        min_font_size=args.min_font_size,
        max_font_size=args.max_font_size,
        width=args.width,
        height=args.height,
        padding_x=args.padding_x,
        padding_y=args.padding_y,
        blur_max=args.blur_max,
        noise_pixels=args.noise_pixels,
        seed=args.seed,
        clean=args.clean,
    )

    dataset = generate_dataset(config)
    print(f"Synthetic dataset root: {dataset.root_dir}")
    print(f"Fonts used: {len(config.font_paths)}")
    print(f"Train manifest: {dataset.train_manifest}")
    print(f"Eval manifest: {dataset.eval_manifest}")
    print(f"Metadata: {dataset.metadata_path}")


if __name__ == "__main__":
    main()
