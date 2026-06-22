from __future__ import annotations

import argparse
import shutil
from pathlib import Path

from common import (
    GENERATED_ROOT,
    MANUSCRIPTS_ROOT,
    SUPPORTED_IMAGE_SUFFIXES,
    create_overlay,
    crop_segment_lines,
    run_kraken_step,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Binarize manuscript page images from Laravel private storage, segment them with Kraken, and crop lines."
    )
    parser.add_argument(
        "--document",
        help="Only process a single manuscript document directory under storage/app/private/manuscripts.",
    )
    parser.add_argument(
        "--page",
        help="Only process a single page stem such as page_0001.",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Rebuild outputs even if a generated page directory already exists.",
    )
    parser.add_argument("--min-width-ratio", type=float, default=0.25)
    parser.add_argument("--min-height", type=int, default=15)
    parser.add_argument("--pad-x", type=int, default=10)
    parser.add_argument("--pad-y", type=int, default=8)
    return parser.parse_args()


def iter_page_images(document_filter: str | None, page_filter: str | None):
    if not MANUSCRIPTS_ROOT.exists():
        return

    for document_dir in sorted(MANUSCRIPTS_ROOT.iterdir()):
        if not document_dir.is_dir():
            continue
        if document_filter and document_dir.name != document_filter:
            continue

        pages_dir = document_dir / "pages"
        if not pages_dir.exists():
            continue

        for image_path in sorted(pages_dir.iterdir()):
            if image_path.suffix.lower() not in SUPPORTED_IMAGE_SUFFIXES:
                continue
            if page_filter and image_path.stem != page_filter:
                continue
            yield document_dir.name, image_path


def main() -> None:
    args = parse_args()

    done: list[str] = []
    skipped: list[str] = []
    failed: list[str] = []

    total_segments_found = 0
    total_lines_saved = 0
    total_segments_filtered = 0

    images = list(iter_page_images(args.document, args.page))
    if not images:
        print(f"No manuscript page images found in: {MANUSCRIPTS_ROOT}")
        return

    for document_name, image_path in images:
        page_stem = image_path.stem
        page_output_dir = GENERATED_ROOT / document_name / "pages" / page_stem
        segmentation_dir = page_output_dir / "segmentation"
        lines_dir = page_output_dir / "lines"
        page_key = f"{document_name}/{page_stem}"

        if page_output_dir.exists():
            if not args.overwrite:
                print(f"SKIPPED: {page_key} already exists in {GENERATED_ROOT}")
                skipped.append(page_key)
                continue
            shutil.rmtree(page_output_dir)

        try:
            segmentation_dir.mkdir(parents=True, exist_ok=True)
            lines_dir.mkdir(parents=True, exist_ok=True)

            binarized_path = segmentation_dir / f"{page_stem}.binarized.png"
            json_path = segmentation_dir / f"{page_stem}.segments.json"
            overlay_path = segmentation_dir / f"{page_stem}.overlay.png"

            run_kraken_step(image_path, binarized_path, "binarize")
            run_kraken_step(binarized_path, json_path, "segment")

            create_overlay(binarized_path, json_path, overlay_path)
            saved, filtered, found, _ = crop_segment_lines(
                image_path=binarized_path,
                json_path=json_path,
                target_dir=lines_dir,
                prefix=page_stem,
                min_width_ratio=args.min_width_ratio,
                min_height=args.min_height,
                pad_x=args.pad_x,
                pad_y=args.pad_y,
            )

            done.append(page_key)
            total_segments_found += found
            total_lines_saved += saved
            total_segments_filtered += filtered

            print(
                f"DONE: {page_key} | segments: {found} | saved lines: {saved} | "
                f"filtered: {filtered}"
            )
        except Exception as exc:  # pragma: no cover - CLI failure reporting
            failed.append(page_key)
            print(f"FAILED: {page_key} | {exc}")

    print("\n========== SUMMARY ==========")
    print(f"Done: {len(done)}")
    print(f"Skipped: {len(skipped)}")
    print(f"Failed: {len(failed)}")
    print(f"Segments found: {total_segments_found}")
    print(f"Lines saved: {total_lines_saved}")
    print(f"Segments filtered: {total_segments_filtered}")

    if done:
        print("\nDone pages:")
        for name in done:
            print(f"  - {name}")

    if skipped:
        print("\nSkipped pages:")
        for name in skipped:
            print(f"  - {name}")

    if failed:
        print("\nFailed pages:")
        for name in failed:
            print(f"  - {name}")

    print("\nFinished.")


if __name__ == "__main__":
    main()
