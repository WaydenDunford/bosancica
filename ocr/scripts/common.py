from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw

PROJECT_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = PROJECT_ROOT / "backend"
OCR_ROOT = PROJECT_ROOT / "ocr"
FONTS_ROOT = OCR_ROOT / "fonts"
MODELS_ROOT = OCR_ROOT / "models"
TRAINING_ROOT = OCR_ROOT / "training"
DATASETS_ROOT = OCR_ROOT / "datasets"
CONFIG_ROOT = OCR_ROOT / "config"
GROUND_TRUTH_ROOT = DATASETS_ROOT / "ground-truth"
GROUND_TRUTH_GENERATED_ROOT = GROUND_TRUTH_ROOT / "generated"
GROUND_TRUTH_SOURCE_IMAGES_ROOT = GROUND_TRUTH_ROOT / "source-images"
GROUND_TRUTH_SOURCE_LINES_ROOT = GROUND_TRUTH_ROOT / "source-lines"
GROUND_TRUTH_TEXT_ROOT = GROUND_TRUTH_ROOT / "text"
SYNTHETIC_DATASETS_ROOT = DATASETS_ROOT / "synthetic-font"
GLYPH_ANALYSIS_ROOT = DATASETS_ROOT / "glyph-analysis"
STORAGE_ROOT = BACKEND_ROOT / "storage" / "app"
PRIVATE_STORAGE_ROOT = STORAGE_ROOT / "private"
PUBLIC_STORAGE_ROOT = STORAGE_ROOT / "public"
BOOKS_ROOT = PRIVATE_STORAGE_ROOT / "books"
MANUSCRIPTS_ROOT = PRIVATE_STORAGE_ROOT / "manuscripts"
GENERATED_ROOT = PRIVATE_STORAGE_ROOT / "generated"
UPLOADS_ROOT = PRIVATE_STORAGE_ROOT / "uploads"

SUPPORTED_IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".tif", ".tiff"}


def resolve_kraken_executable() -> Path:
    candidates = [
        OCR_ROOT / ".venv" / "Scripts" / "kraken.exe",
        OCR_ROOT / ".venv" / "bin" / "kraken",
    ]

    for candidate in candidates:
        if candidate.exists():
            return candidate

    kraken_on_path = shutil.which("kraken")
    if kraken_on_path:
        return Path(kraken_on_path)

    raise FileNotFoundError(
        "Kraken executable not found. Expected it in ocr/.venv or on PATH."
    )


def resolve_ketos_executable() -> Path:
    candidates = [
        OCR_ROOT / ".venv" / "Scripts" / "ketos.exe",
        OCR_ROOT / ".venv" / "bin" / "ketos",
    ]

    for candidate in candidates:
        if candidate.exists():
            return candidate

    ketos_on_path = shutil.which("ketos")
    if ketos_on_path:
        return Path(ketos_on_path)

    raise FileNotFoundError(
        "Ketos executable not found. Expected it in ocr/.venv or on PATH."
    )


def run_command(command: list[object], cwd: Path = PROJECT_ROOT) -> None:
    display_command = [str(part) for part in command]
    print(" ".join(display_command))
    subprocess.run(display_command, check=True, cwd=cwd)


def run_kraken_step(input_path: Path, output_path: Path, step: str) -> None:
    run_command([resolve_kraken_executable(), "-i", input_path, output_path, step])


def create_overlay(image_path: Path, json_path: Path, overlay_path: Path) -> None:
    image = Image.open(image_path).convert("RGB")
    draw = ImageDraw.Draw(image)

    with json_path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)

    for index, line in enumerate(data.get("lines", []), start=1):
        x1, y1, x2, y2 = line["bbox"]
        draw.rectangle([x1, y1, x2, y2], outline="red", width=2)
        draw.text((x1, max(0, y1 - 14)), str(index), fill="red")

    image.save(overlay_path)


def crop_segment_lines(
    image_path: Path,
    json_path: Path,
    target_dir: Path,
    prefix: str,
    min_width_ratio: float,
    min_height: int,
    pad_x: int,
    pad_y: int,
) -> tuple[int, int, int, list[str]]:
    image = Image.open(image_path).convert("RGB")

    with json_path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)

    page_width, page_height = image.size
    saved = 0
    filtered = 0
    line_numbers: list[str] = []

    for index, line in enumerate(data.get("lines", []), start=1):
        x1, y1, x2, y2 = line["bbox"]
        width = x2 - x1
        height = y2 - y1

        if width < page_width * min_width_ratio or height < min_height:
            filtered += 1
            continue

        x1 = max(0, x1 - pad_x)
        y1 = max(0, y1 - pad_y)
        x2 = min(page_width, x2 + pad_x)
        y2 = min(page_height, y2 + pad_y)

        line_number = f"{index:04d}"
        crop = image.crop((x1, y1, x2, y2))
        crop.save(target_dir / f"{prefix}_{line_number}.png")

        saved += 1
        line_numbers.append(line_number)

    return saved, filtered, len(data.get("lines", [])), line_numbers
