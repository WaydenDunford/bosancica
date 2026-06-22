from __future__ import annotations

import argparse
import shutil
from pathlib import Path

from common import (
    GROUND_TRUTH_GENERATED_ROOT,
    GROUND_TRUTH_SOURCE_IMAGES_ROOT,
    GROUND_TRUTH_SOURCE_LINES_ROOT,
    GROUND_TRUTH_TEXT_ROOT,
    SUPPORTED_IMAGE_SUFFIXES,
    create_overlay,
    crop_segment_lines,
    run_kraken_step,
)

SOURCE_IMAGES_DIR = GROUND_TRUTH_SOURCE_IMAGES_ROOT
SOURCE_LINES_DIR = GROUND_TRUTH_SOURCE_LINES_ROOT
GT_TEXT_DIR = GROUND_TRUTH_TEXT_ROOT
GENERATED_DIR = GROUND_TRUTH_GENERATED_ROOT


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Prepare segmented source lines and empty Kraken GT files."
    )
    parser.add_argument(
        "--image",
        help="Only process a single source-image stem such as rukopis1_lat.",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Rebuild outputs even if the source-line and GT folders already exist.",
    )
    parser.add_argument("--min-width-ratio", type=float, default=0.25)
    parser.add_argument("--min-height", type=int, default=15)
    parser.add_argument("--pad-x", type=int, default=10)
    parser.add_argument("--pad-y", type=int, default=8)
    return parser.parse_args()


def create_empty_gt_files(target_stem: str, line_numbers: list[str]) -> tuple[int, int]:
    gt_text_page_dir = GT_TEXT_DIR / target_stem
    gt_text_page_dir.mkdir(parents=True, exist_ok=True)

    created = 0
    existing = 0

    for line_number in line_numbers:
        gt_path = gt_text_page_dir / f"{target_stem}_{line_number}.gt.txt"
        if gt_path.exists():
            existing += 1
            continue

        gt_path.write_text("", encoding="utf-8")
        created += 1

    return created, existing


def main() -> None:
    args = parse_args()

    done: list[str] = []
    skipped: list[str] = []
    failed: list[str] = []

    total_segments_found = 0
    total_source_lines_saved = 0
    total_segments_filtered = 0
    total_gt_created = 0
    total_gt_existing = 0

    SOURCE_IMAGES_DIR.mkdir(parents=True, exist_ok=True)
    SOURCE_LINES_DIR.mkdir(parents=True, exist_ok=True)
    GT_TEXT_DIR.mkdir(parents=True, exist_ok=True)
    GENERATED_DIR.mkdir(parents=True, exist_ok=True)

    images = [
        path
        for path in sorted(SOURCE_IMAGES_DIR.iterdir())
        if path.suffix.lower() in SUPPORTED_IMAGE_SUFFIXES
        and (not args.image or path.stem == args.image)
    ]

    if not images:
        print(f"No images found in: {SOURCE_IMAGES_DIR}")
        return

    for image_path in images:
        stem = image_path.stem
        target_stem = stem.removesuffix("_lat")
        source_lines_dir = SOURCE_LINES_DIR / stem
        generated_dir = GENERATED_DIR / stem
        gt_text_page_dir = GT_TEXT_DIR / target_stem

        if source_lines_dir.exists() and gt_text_page_dir.exists():
            if not args.overwrite:
                print(f"SKIPPED: {stem} already prepared")
                skipped.append(stem)
                continue
            shutil.rmtree(source_lines_dir, ignore_errors=True)
            shutil.rmtree(generated_dir, ignore_errors=True)
            shutil.rmtree(gt_text_page_dir, ignore_errors=True)

        try:
            source_lines_dir.mkdir(parents=True, exist_ok=True)
            generated_dir.mkdir(parents=True, exist_ok=True)

            binarized_path = generated_dir / f"{stem}_bw.png"
            json_path = generated_dir / f"{stem}.json"
            overlay_path = generated_dir / f"{stem}_segments_overlay.png"

            run_kraken_step(image_path, binarized_path, "binarize")
            run_kraken_step(binarized_path, json_path, "segment")
            create_overlay(binarized_path, json_path, overlay_path)

            saved, filtered, found, line_numbers = crop_segment_lines(
                image_path=binarized_path,
                json_path=json_path,
                target_dir=source_lines_dir,
                prefix=stem,
                min_width_ratio=args.min_width_ratio,
                min_height=args.min_height,
                pad_x=args.pad_x,
                pad_y=args.pad_y,
            )

            gt_created, gt_existing = create_empty_gt_files(target_stem, line_numbers)

            done.append(stem)
            total_segments_found += found
            total_source_lines_saved += saved
            total_segments_filtered += filtered
            total_gt_created += gt_created
            total_gt_existing += gt_existing

            print(
                f"DONE: {stem} | segments: {found} | source lines: {saved} | "
                f"filtered: {filtered} | gt created: {gt_created} | gt existing: {gt_existing}"
            )
        except Exception as exc:  # pragma: no cover - CLI failure reporting
            failed.append(stem)
            print(f"FAILED: {stem} | {exc}")

    print("\n========== SUMMARY ==========")
    print(f"Done: {len(done)}")
    print(f"Skipped: {len(skipped)}")
    print(f"Failed: {len(failed)}")
    print(f"Segments found: {total_segments_found}")
    print(f"Source lines saved: {total_source_lines_saved}")
    print(f"Segments filtered: {total_segments_filtered}")
    print(f"GT files created: {total_gt_created}")
    print(f"GT files already existed: {total_gt_existing}")

    if done:
        print("\nDone images:")
        for name in done:
            print(f"  - {name}")

    if skipped:
        print("\nSkipped images:")
        for name in skipped:
            print(f"  - {name}")

    if failed:
        print("\nFailed images:")
        for name in failed:
            print(f"  - {name}")

    print("\nFinished.")


if __name__ == "__main__":
    main()
