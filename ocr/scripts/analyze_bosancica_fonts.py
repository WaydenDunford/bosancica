from __future__ import annotations

import argparse
import json
import shutil
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from skimage.measure import euler_number, label, regionprops

from common import CONFIG_ROOT, GLYPH_ANALYSIS_ROOT
from generate_synthetic_font_dataset import build_font_run_label, resolve_font_paths

try:
    from fontTools.ttLib import TTFont
except ImportError as error:
    raise SystemExit(
        "fonttools is required for font analysis. Install the OCR requirements first."
    ) from error

DEFAULT_INVENTORY_PATH = CONFIG_ROOT / "bosancica_letter_inventory.json"
QUESTION_GLYPH_NAMES = {"question"}


@dataclass
class LetterSpec:
    latin: str
    input_characters: list[str]
    notes: str | None = None


@dataclass
class FontMetadata:
    path: Path
    family_name: str
    style_name: str
    full_name: str
    postscript_name: str
    version: str
    cmap: dict[int, str]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Analyzes Bosancica fonts, renders per-letter glyph variants, and exports "
            "training-friendly image and JSON features."
        )
    )
    parser.add_argument(
        "--font",
        action="append",
        help=(
            "Path to a Bosancica-compatible .ttf/.otf font file. Repeat to mix multiple fonts. "
            "If omitted, all fonts in ocr/fonts are analyzed."
        ),
    )
    parser.add_argument("--inventory", default=str(DEFAULT_INVENTORY_PATH))
    parser.add_argument("--output-root", default=str(GLYPH_ANALYSIS_ROOT))
    parser.add_argument("--render-size", type=int, default=192)
    parser.add_argument("--font-size", type=int, default=140)
    parser.add_argument("--crop-padding", type=int, default=10)
    parser.add_argument("--normalized-size", type=int, default=64)
    parser.add_argument("--normalized-padding", type=int, default=6)
    parser.add_argument("--threshold", type=int, default=235)
    parser.add_argument("--clean", action="store_true")
    return parser.parse_args()


def get_name(tt_font: TTFont, name_id: int) -> str:
    for record in tt_font["name"].names:
        if record.nameID != name_id:
            continue
        try:
            value = record.toUnicode().strip()
        except Exception:
            value = record.string.decode(errors="ignore").strip()
        if value:
            return value
    return ""


def load_font_metadata(font_path: Path) -> FontMetadata:
    tt_font = TTFont(str(font_path))
    cmap: dict[int, str] = {}
    for table in tt_font["cmap"].tables:
        cmap.update(table.cmap)

    metadata = FontMetadata(
        path=font_path.resolve(),
        family_name=get_name(tt_font, 1) or font_path.stem,
        style_name=get_name(tt_font, 2) or "Regular",
        full_name=get_name(tt_font, 4) or font_path.stem,
        postscript_name=get_name(tt_font, 6) or font_path.stem,
        version=get_name(tt_font, 5) or "",
        cmap=cmap,
    )
    tt_font.close()
    return metadata


def load_inventory(path: Path) -> list[LetterSpec]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    letters = payload.get("letters")

    if not isinstance(letters, list) or not letters:
        raise ValueError(f"Inventory file does not contain a non-empty 'letters' list: {path}")

    specs: list[LetterSpec] = []
    for item in letters:
        if not isinstance(item, dict):
            raise ValueError("Each letter inventory item must be a JSON object.")

        latin = str(item.get("latin", "")).strip()
        if not latin:
            raise ValueError("Each letter inventory item must define 'latin'.")

        raw_inputs = item.get("input_characters") or [latin]
        if not isinstance(raw_inputs, list) or not raw_inputs:
            raise ValueError(f"Letter '{latin}' must provide a non-empty input_characters list.")

        input_characters = [str(value) for value in raw_inputs if str(value)]
        specs.append(
            LetterSpec(
                latin=latin,
                input_characters=input_characters,
                notes=str(item.get("notes")).strip() if item.get("notes") else None,
            )
        )

    return specs


def create_run_dirs(output_root: Path, clean: bool, run_label: str) -> tuple[Path, Path, Path]:
    if clean and output_root.exists():
        shutil.rmtree(output_root)

    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    run_dir = output_root / f"{timestamp}_{run_label}"
    letters_dir = run_dir / "letters"
    reports_dir = run_dir / "reports"
    letters_dir.mkdir(parents=True, exist_ok=True)
    reports_dir.mkdir(parents=True, exist_ok=True)
    return run_dir, letters_dir, reports_dir


def char_supported(font: FontMetadata, input_character: str) -> tuple[bool, str | None]:
    if not input_character:
        return False, None

    glyph_name = font.cmap.get(ord(input_character[0]))
    if glyph_name is None:
        return False, None

    if input_character != "?" and glyph_name.lower() in QUESTION_GLYPH_NAMES:
        return False, glyph_name

    return True, glyph_name


def render_glyph_image(
    font_path: Path,
    input_character: str,
    render_size: int,
    font_size: int,
    crop_padding: int,
) -> tuple[Image.Image, tuple[int, int, int, int], tuple[int, int, int, int]]:
    font = ImageFont.truetype(str(font_path), font_size)
    image = Image.new("L", (render_size, render_size), color=255)
    draw = ImageDraw.Draw(image)
    bbox = draw.textbbox((0, 0), input_character, font=font)

    if bbox is None:
        raise ValueError(f"No glyph bounding box was produced for '{input_character}'.")

    glyph_width = bbox[2] - bbox[0]
    glyph_height = bbox[3] - bbox[1]
    if glyph_width <= 0 or glyph_height <= 0:
        raise ValueError(f"Glyph '{input_character}' produced an empty bounding box.")

    anchor_x = ((render_size - glyph_width) // 2) - bbox[0]
    anchor_y = ((render_size - glyph_height) // 2) - bbox[1]
    draw.text((anchor_x, anchor_y), input_character, font=font, fill=0)

    pixels = np.asarray(image)
    ink_positions = np.argwhere(pixels < 250)
    if ink_positions.size == 0:
        raise ValueError(f"Glyph '{input_character}' rendered with no visible ink.")

    top = max(0, int(ink_positions[:, 0].min()) - crop_padding)
    bottom = min(render_size, int(ink_positions[:, 0].max()) + crop_padding + 1)
    left = max(0, int(ink_positions[:, 1].min()) - crop_padding)
    right = min(render_size, int(ink_positions[:, 1].max()) + crop_padding + 1)
    crop_box = (left, top, right, bottom)

    return image.crop(crop_box), bbox, crop_box


def normalize_glyph_image(
    glyph_image: Image.Image,
    normalized_size: int,
    normalized_padding: int,
) -> tuple[Image.Image, tuple[int, int, int, int]]:
    pixels = np.asarray(glyph_image)
    ink_positions = np.argwhere(pixels < 250)
    if ink_positions.size == 0:
        raise ValueError("The cropped glyph image contains no visible ink.")

    top = int(ink_positions[:, 0].min())
    bottom = int(ink_positions[:, 0].max()) + 1
    left = int(ink_positions[:, 1].min())
    right = int(ink_positions[:, 1].max()) + 1
    tight_image = glyph_image.crop((left, top, right, bottom))

    inner_box = max(1, normalized_size - (normalized_padding * 2))
    width, height = tight_image.size
    scale = min(inner_box / max(1, width), inner_box / max(1, height))
    resized_width = max(1, int(round(width * scale)))
    resized_height = max(1, int(round(height * scale)))
    resized_image = tight_image.resize((resized_width, resized_height), Image.Resampling.LANCZOS)

    normalized_image = Image.new("L", (normalized_size, normalized_size), color=255)
    paste_x = (normalized_size - resized_width) // 2
    paste_y = (normalized_size - resized_height) // 2
    normalized_image.paste(resized_image, (paste_x, paste_y))

    return normalized_image, (paste_x, paste_y, resized_width, resized_height)


def extract_features(normalized_image: Image.Image, threshold: int) -> dict[str, object]:
    pixels = np.asarray(normalized_image, dtype=np.uint8)
    mask = pixels < threshold
    ink_positions = np.argwhere(mask)

    if ink_positions.size == 0:
        raise ValueError("The normalized glyph image contains no foreground pixels.")

    top = int(ink_positions[:, 0].min())
    bottom = int(ink_positions[:, 0].max()) + 1
    left = int(ink_positions[:, 1].min())
    right = int(ink_positions[:, 1].max()) + 1

    centroid_y = float(ink_positions[:, 0].mean())
    centroid_x = float(ink_positions[:, 1].mean())
    mask_height, mask_width = mask.shape
    component_labels = label(mask.astype(np.uint8), connectivity=2)
    components = int(component_labels.max())
    properties = regionprops(component_labels)
    primary_region = max(properties, key=lambda item: item.area)
    hu_moments = [round(float(value), 8) for value in primary_region.moments_hu.tolist()]
    glyph_euler = int(euler_number(mask.astype(np.uint8), connectivity=2))

    return {
        "normalized_size": [int(mask_width), int(mask_height)],
        "threshold": threshold,
        "ink_density": round(float(mask.mean()), 6),
        "bbox": {
            "left": left,
            "top": top,
            "right": right,
            "bottom": bottom,
            "width": right - left,
            "height": bottom - top,
            "width_ratio": round((right - left) / mask_width, 6),
            "height_ratio": round((bottom - top) / mask_height, 6),
        },
        "centroid": {
            "x": round(centroid_x / max(1, mask_width - 1), 6),
            "y": round(centroid_y / max(1, mask_height - 1), 6),
        },
        "projection_profiles": {
            "horizontal": [round(float(value), 6) for value in (mask.sum(axis=1) / mask_width).tolist()],
            "vertical": [round(float(value), 6) for value in (mask.sum(axis=0) / mask_height).tolist()],
        },
        "topology": {
            "connected_components": components,
            "euler_number": glyph_euler,
            "estimated_holes": max(0, components - glyph_euler),
        },
        "hu_moments": hu_moments,
        "pixel_values": pixels.tolist(),
    }


def pixel_distance(first_pixels: list[list[int]], second_pixels: list[list[int]]) -> float:
    first = np.asarray(first_pixels, dtype=np.float32) / 255.0
    second = np.asarray(second_pixels, dtype=np.float32) / 255.0
    return round(float(np.mean(np.abs(first - second))), 6)


def summarize_letter_variants(variants: list[dict[str, object]]) -> dict[str, object]:
    pairwise_distances: list[float] = []
    for first_index in range(len(variants)):
        for second_index in range(first_index + 1, len(variants)):
            pairwise_distances.append(
                pixel_distance(
                    variants[first_index]["features"]["pixel_values"],
                    variants[second_index]["features"]["pixel_values"],
                )
            )

    fonts = sorted({str(variant["font"]["full_name"]) for variant in variants})
    inputs = sorted({str(variant["input_character"]) for variant in variants})

    summary: dict[str, object] = {
        "variant_count": len(variants),
        "fonts": fonts,
        "input_characters": inputs,
    }

    if pairwise_distances:
        summary["pairwise_distance"] = {
            "min": min(pairwise_distances),
            "max": max(pairwise_distances),
            "mean": round(sum(pairwise_distances) / len(pairwise_distances), 6),
        }

    return summary


def main() -> None:
    args = parse_args()
    inventory_path = Path(args.inventory).expanduser().resolve()
    output_root = Path(args.output_root).expanduser().resolve()
    font_paths = resolve_font_paths(args.font)
    inventory = load_inventory(inventory_path)
    font_metadata = [load_font_metadata(path) for path in font_paths]
    run_label = build_font_run_label(font_paths)
    run_dir, letters_dir, reports_dir = create_run_dirs(output_root, args.clean, run_label)

    manifest_path = run_dir / "glyph_manifest.jsonl"
    summary_path = run_dir / "summary.json"
    font_inventory_path = reports_dir / "font_inventory.json"
    letter_summary_path = reports_dir / "letter_summary.json"

    manifest_entries: list[dict[str, object]] = []
    letter_variants: dict[str, list[dict[str, object]]] = {spec.latin: [] for spec in inventory}
    letter_counters: dict[str, int] = {spec.latin: 0 for spec in inventory}

    for spec in inventory:
        letter_dir = letters_dir / spec.latin
        letter_dir.mkdir(parents=True, exist_ok=True)

        for font in font_metadata:
            for input_character in spec.input_characters:
                supported, glyph_name = char_supported(font, input_character)
                if not supported:
                    continue

                letter_counters[spec.latin] += 1
                variant_index = letter_counters[spec.latin]
                variant_stem = f"{spec.latin}{variant_index}"

                glyph_image, raw_bbox, crop_box = render_glyph_image(
                    font_path=font.path,
                    input_character=input_character,
                    render_size=args.render_size,
                    font_size=args.font_size,
                    crop_padding=args.crop_padding,
                )
                normalized_image, normalized_box = normalize_glyph_image(
                    glyph_image=glyph_image,
                    normalized_size=args.normalized_size,
                    normalized_padding=args.normalized_padding,
                )
                features = extract_features(normalized_image=normalized_image, threshold=args.threshold)

                image_path = letter_dir / f"{variant_stem}.png"
                normalized_path = letter_dir / f"{variant_stem}.normalized.png"
                feature_path = letter_dir / f"{variant_stem}.features.json"

                glyph_image.save(image_path)
                normalized_image.save(normalized_path)

                feature_payload = {
                    "label": spec.latin,
                    "variant_name": variant_stem,
                    "input_character": input_character,
                    "font": {
                        "path": str(font.path),
                        "family_name": font.family_name,
                        "style_name": font.style_name,
                        "full_name": font.full_name,
                        "postscript_name": font.postscript_name,
                        "version": font.version,
                        "glyph_name": glyph_name,
                    },
                    "rendering": {
                        "render_size": args.render_size,
                        "font_size": args.font_size,
                        "crop_padding": args.crop_padding,
                        "normalized_size": args.normalized_size,
                        "normalized_padding": args.normalized_padding,
                        "raw_bbox": list(raw_bbox),
                        "crop_box": list(crop_box),
                        "normalized_box": list(normalized_box),
                    },
                    "features": features,
                }
                feature_path.write_text(
                    json.dumps(feature_payload, indent=2, ensure_ascii=False),
                    encoding="utf-8",
                )

                manifest_entry = {
                    "label": spec.latin,
                    "variant_name": variant_stem,
                    "input_character": input_character,
                    "image_path": str(image_path.resolve()),
                    "normalized_image_path": str(normalized_path.resolve()),
                    "feature_path": str(feature_path.resolve()),
                    "font": feature_payload["font"],
                }
                manifest_entries.append(manifest_entry)
                letter_variants[spec.latin].append(feature_payload)

    manifest_path.write_text(
        "\n".join(json.dumps(entry, ensure_ascii=False) for entry in manifest_entries) + "\n",
        encoding="utf-8",
    )

    font_inventory_report: list[dict[str, object]] = []
    for font in font_metadata:
        supported_letters: list[str] = []
        missing_letters: list[str] = []
        for spec in inventory:
            if any(char_supported(font, input_character)[0] for input_character in spec.input_characters):
                supported_letters.append(spec.latin)
            else:
                missing_letters.append(spec.latin)

        font_inventory_report.append(
            {
                "path": str(font.path),
                "family_name": font.family_name,
                "style_name": font.style_name,
                "full_name": font.full_name,
                "postscript_name": font.postscript_name,
                "version": font.version,
                "mapped_codepoints": len(font.cmap),
                "supported_letters": supported_letters,
                "missing_letters": missing_letters,
            }
        )

    letter_summary = {
        latin: summarize_letter_variants(variants)
        for latin, variants in letter_variants.items()
        if variants
    }

    summary = {
        "script": str(Path(__file__).resolve()),
        "generated_at": datetime.now().isoformat(),
        "inventory_path": str(inventory_path),
        "output_root": str(run_dir),
        "fonts_analyzed": len(font_metadata),
        "letters_requested": len(inventory),
        "glyph_variants_generated": len(manifest_entries),
        "methods": [
            "fontTools cmap inspection for font coverage and metadata",
            "Pillow rendering and cropping for glyph image extraction",
            "size-normalized 64x64 grayscale glyph export for ML-friendly inputs",
            "scikit-image connected-component, topology, centroid, Hu moments, and projection features",
        ],
        "artifacts": {
            "letters_dir": str(letters_dir),
            "manifest": str(manifest_path),
            "font_inventory": str(font_inventory_path),
            "letter_summary": str(letter_summary_path),
        },
    }

    font_inventory_path.write_text(
        json.dumps(font_inventory_report, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    letter_summary_path.write_text(
        json.dumps(letter_summary, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    summary_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"Glyph analysis root: {run_dir}")
    print(f"Fonts analyzed: {len(font_metadata)}")
    print(f"Letter classes requested: {len(inventory)}")
    print(f"Glyph variants generated: {len(manifest_entries)}")
    print(f"Manifest: {manifest_path}")
    print(f"Summary: {summary_path}")


if __name__ == "__main__":
    main()
