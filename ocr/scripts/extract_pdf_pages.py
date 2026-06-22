from __future__ import annotations

import argparse
import json
from io import BytesIO
from pathlib import Path

from PIL import Image

from common import BOOKS_ROOT, MANUSCRIPTS_ROOT, PROJECT_ROOT


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Extract manuscript page images from PDF books into Laravel private storage. "
            "When no input is provided the script scans storage/app/private/books for source.pdf files."
        )
    )
    parser.add_argument(
        "inputs",
        nargs="*",
        help=(
            "PDF file(s) or directory/directories containing PDF files. "
            "Defaults to source.pdf files under storage/app/private/books."
        ),
    )
    parser.add_argument(
        "--document-name",
        help="Target manuscript directory name. Only valid when exactly one PDF input is resolved.",
    )
    parser.add_argument(
        "--output-root",
        default=str(MANUSCRIPTS_ROOT),
        help="Root directory that will receive {document_name}/pages/page_0001.png outputs.",
    )
    parser.add_argument(
        "--mode",
        choices=("auto", "extract", "render"),
        default="auto",
        help="auto prefers direct embedded-image extraction and falls back to rendering.",
    )
    parser.add_argument(
        "--dpi",
        type=int,
        default=300,
        help="Render DPI used when pages are rasterized.",
    )
    parser.add_argument(
        "--page-filter",
        choices=("manuscript-only", "all"),
        default="manuscript-only",
        help="manuscript-only keeps only pages that contain one or more significant manuscript images.",
    )
    parser.add_argument(
        "--embedded-min-coverage",
        type=float,
        default=0.20,
        help=(
            "Minimum page-area coverage required for an embedded image to count as a manuscript image. "
            "On these books a value around 0.20 works better than full-page thresholds."
        ),
    )
    parser.add_argument(
        "--crop-margin",
        type=int,
        default=12,
        help="Extra pixels added around manuscript image bounds when a clipped render is used.",
    )
    parser.add_argument("--start-page", type=int, default=1, help="1-based start page.")
    parser.add_argument("--end-page", type=int, help="1-based end page, inclusive.")
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Replace existing extracted page PNG files.",
    )
    return parser.parse_args()


def load_fitz():
    try:
        import fitz  # type: ignore
    except ImportError as exc:  # pragma: no cover - environment-specific dependency
        raise RuntimeError(
            "PyMuPDF is required for PDF extraction. Install the PyMuPDF package first."
        ) from exc
    return fitz


def collect_directory_pdfs(directory: Path) -> list[Path]:
    source_pdfs = sorted(path.resolve() for path in directory.rglob("source.pdf"))
    if source_pdfs:
        return source_pdfs

    return sorted(
        path.resolve()
        for path in directory.rglob("*.pdf")
        if path.stem.lower() != "latinica"
    )


def resolve_pdf_inputs(inputs: list[str]) -> list[Path]:
    resolved_inputs = [Path(item).expanduser().resolve() for item in inputs] if inputs else [BOOKS_ROOT]
    pdf_paths: list[Path] = []

    for input_path in resolved_inputs:
        if not input_path.exists():
            raise FileNotFoundError(f"Input path not found: {input_path}")

        if input_path.is_dir():
            pdf_paths.extend(collect_directory_pdfs(input_path))
            continue

        if input_path.suffix.lower() != ".pdf":
            raise ValueError(f"Expected a PDF file or directory, got: {input_path}")
        pdf_paths.append(input_path)

    if not pdf_paths:
        raise FileNotFoundError(
            f"No PDF files found in the requested inputs. Default search root is: {BOOKS_ROOT}"
        )

    unique_pdfs: list[Path] = []
    seen: set[Path] = set()
    for pdf_path in pdf_paths:
        if pdf_path not in seen:
            seen.add(pdf_path)
            unique_pdfs.append(pdf_path)
    return unique_pdfs


def derive_document_name(pdf_path: Path) -> str:
    if pdf_path.stem.lower() in {"source", "latinica"}:
        return pdf_path.parent.name
    return pdf_path.stem


def to_project_relative_path(path: Path) -> str:
    resolved = path.expanduser().resolve()
    try:
        return resolved.relative_to(PROJECT_ROOT).as_posix()
    except ValueError:
        return str(resolved)


def collect_significant_images(page, min_coverage: float) -> list[dict[str, object]]:
    page_area = page.rect.width * page.rect.height
    if not page_area:
        return []

    significant_images: list[dict[str, object]] = []
    for image in page.get_images(full=True):
        xref = image[0]
        for rect in page.get_image_rects(xref):
            coverage = (rect.width * rect.height) / page_area
            if coverage >= min_coverage:
                significant_images.append(
                    {
                        "xref": xref,
                        "rect": rect,
                        "coverage": coverage,
                    }
                )
    return significant_images


def extract_significant_embedded_image(document, significant_images: list[dict[str, object]]) -> Image.Image | None:
    if len(significant_images) != 1:
        return None

    xref = int(significant_images[0]["xref"])
    extracted = document.extract_image(xref)
    if not extracted or "image" not in extracted:
        return None

    with Image.open(BytesIO(extracted["image"])) as image:
        if image.mode not in ("RGB", "L"):
            image = image.convert("RGB")
        return image.copy()


def build_union_clip(fitz_module, page, significant_images: list[dict[str, object]], crop_margin: int):
    union_rect = None
    for image_data in significant_images:
        rect = image_data["rect"]
        union_rect = fitz_module.Rect(rect) if union_rect is None else union_rect | rect

    if union_rect is None:
        return None

    union_rect.x0 = max(page.rect.x0, union_rect.x0 - crop_margin)
    union_rect.y0 = max(page.rect.y0, union_rect.y0 - crop_margin)
    union_rect.x1 = min(page.rect.x1, union_rect.x1 + crop_margin)
    union_rect.y1 = min(page.rect.y1, union_rect.y1 + crop_margin)
    return union_rect


def render_page_with_fitz(page, output_path: Path, dpi: int, clip=None) -> str:
    pixmap = page.get_pixmap(dpi=dpi, alpha=False, clip=clip)
    pixmap.save(str(output_path))
    return "render-fitz" if clip is None else "render-fitz-clip"


def render_page_with_pdf2image(
    pdf_path: Path,
    page_number: int,
    output_path: Path,
    dpi: int,
) -> str:
    try:
        from pdf2image import convert_from_path
    except ImportError as exc:  # pragma: no cover - environment-specific dependency
        raise RuntimeError(
            "Rendering fallback needs pdf2image. Install pdf2image and Poppler."
        ) from exc

    images = convert_from_path(
        str(pdf_path),
        dpi=dpi,
        first_page=page_number,
        last_page=page_number,
        fmt="png",
        single_file=True,
    )
    if not images:
        raise RuntimeError(f"pdf2image returned no image for page {page_number}.")

    images[0].save(output_path, format="PNG")
    return "render-pdf2image"


def write_page_image(
    fitz_module,
    pdf_path: Path,
    document,
    page,
    page_number: int,
    output_path: Path,
    mode: str,
    dpi: int,
    min_coverage: float,
    crop_margin: int,
) -> tuple[str, list[dict[str, object]]]:
    significant_images = collect_significant_images(page, min_coverage)

    if mode in {"auto", "extract"} and significant_images:
        embedded_image = extract_significant_embedded_image(document, significant_images)
        if embedded_image is not None:
            embedded_image.save(output_path, format="PNG")
            return "embedded-image", significant_images
        if mode == "extract":
            raise RuntimeError(
                f"Page {page_number} does not expose a single extractable manuscript image."
            )

    clip_rect = build_union_clip(fitz_module, page, significant_images, crop_margin) if significant_images else None
    try:
        method = render_page_with_fitz(page, output_path, dpi, clip=clip_rect)
        return method, significant_images
    except Exception:
        if clip_rect is not None:
            raise RuntimeError(
                f"Unable to clip-render manuscript image on page {page_number}; pdf2image fallback "
                "does not support clipped regions."
            )
        method = render_page_with_pdf2image(pdf_path, page_number, output_path, dpi)
        return method, significant_images


def extract_pdf(
    fitz_module,
    pdf_path: Path,
    output_root: Path,
    document_name: str,
    mode: str,
    page_filter: str,
    dpi: int,
    min_coverage: float,
    crop_margin: int,
    start_page: int,
    end_page: int | None,
    overwrite: bool,
) -> dict[str, object]:
    output_dir = output_root / document_name / "pages"
    output_dir.mkdir(parents=True, exist_ok=True)
    source_pdf_reference = to_project_relative_path(pdf_path)

    pdf_document = fitz_module.open(pdf_path)
    final_end_page = end_page or pdf_document.page_count
    if final_end_page < start_page:
        raise ValueError("--end-page must be greater than or equal to --start-page.")

    done = 0
    skipped_existing = 0
    skipped_no_manuscript = 0
    manifest_entries: list[dict[str, object]] = []
    output_index = 1

    for page_number in range(start_page, min(final_end_page, pdf_document.page_count) + 1):
        page = pdf_document.load_page(page_number - 1)
        significant_images = collect_significant_images(page, min_coverage)

        if page_filter == "manuscript-only" and not significant_images:
            skipped_no_manuscript += 1
            continue

        output_path = output_dir / f"page_{output_index:04d}.png"
        if output_path.exists() and not overwrite:
            print(f"SKIPPED: {document_name} -> page_{output_index:04d}.png already exists")
            skipped_existing += 1
            output_index += 1
            continue

        method, written_images = write_page_image(
            fitz_module=fitz_module,
            pdf_path=pdf_path,
            document=pdf_document,
            page=page,
            page_number=page_number,
            output_path=output_path,
            mode=mode,
            dpi=dpi,
            min_coverage=min_coverage,
            crop_margin=crop_margin,
        )
        done += 1
        print(f"DONE: {document_name} -> page_{output_index:04d}.png from PDF page {page_number} via {method}")

        manifest_entries.append(
            {
                "output_file": output_path.name,
                "source_pdf": source_pdf_reference,
                "source_pdf_page": page_number,
                "method": method,
                "significant_images": [
                    {
                        "xref": int(image_data["xref"]),
                        "coverage": round(float(image_data["coverage"]), 4),
                        "rect": [
                            round(float(image_data["rect"].x0), 2),
                            round(float(image_data["rect"].y0), 2),
                            round(float(image_data["rect"].x1), 2),
                            round(float(image_data["rect"].y1), 2),
                        ],
                    }
                    for image_data in written_images
                ],
            }
        )
        output_index += 1

    pdf_document.close()

    manifest_path = output_dir.parent / "extraction_manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "document_name": document_name,
                "source_pdf": source_pdf_reference,
                "page_filter": page_filter,
                "embedded_min_coverage": min_coverage,
                "crop_margin": crop_margin,
                "pages_written": done,
                "pages_skipped_existing": skipped_existing,
                "pages_skipped_without_manuscript": skipped_no_manuscript,
                "pages": manifest_entries,
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    return {
        "document_name": document_name,
        "output_dir": output_dir,
        "manifest_path": manifest_path,
        "pages_written": done,
        "pages_skipped_existing": skipped_existing,
        "pages_skipped_without_manuscript": skipped_no_manuscript,
    }


def main() -> None:
    args = parse_args()
    output_root = Path(args.output_root).expanduser().resolve()
    pdf_paths = resolve_pdf_inputs(args.inputs)
    if args.document_name and len(pdf_paths) != 1:
        raise ValueError("--document-name can only be used when exactly one PDF input is resolved.")

    fitz = load_fitz()
    start_page = max(1, args.start_page)
    summaries: list[dict[str, object]] = []

    for pdf_path in pdf_paths:
        document_name = args.document_name or derive_document_name(pdf_path)
        summary = extract_pdf(
            fitz_module=fitz,
            pdf_path=pdf_path,
            output_root=output_root,
            document_name=document_name,
            mode=args.mode,
            page_filter=args.page_filter,
            dpi=args.dpi,
            min_coverage=args.embedded_min_coverage,
            crop_margin=args.crop_margin,
            start_page=start_page,
            end_page=args.end_page,
            overwrite=args.overwrite,
        )
        summaries.append(summary)

    print("\n========== SUMMARY ==========")
    for summary in summaries:
        print(f"Document: {summary['document_name']}")
        print(f"Output directory: {summary['output_dir']}")
        print(f"Manifest: {summary['manifest_path']}")
        print(f"Pages written: {summary['pages_written']}")
        print(f"Pages skipped (existing): {summary['pages_skipped_existing']}")
        print(f"Pages skipped (no manuscript image): {summary['pages_skipped_without_manuscript']}")
        print("")


if __name__ == "__main__":
    main()
