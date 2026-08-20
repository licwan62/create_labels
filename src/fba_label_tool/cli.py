from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pymupdf

from .config import ConfigError, load_config
from .extractor import PageExtractionError, extract_page, inspect_page
from .filename import sanitize_filename
from .mapping import MappingError, load_mapping
from .renderer import RenderError, render_label
from .report import SUCCESS_STATUSES, write_errors, write_inspection, write_manifest


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="fba-label-tool", description="Split and rebuild Amazon FBA PDF labels")
    subparsers = parser.add_subparsers(dest="command", required=True)

    build = subparsers.add_parser("build", help="Build individual label PDFs")
    build.add_argument("--input", required=True, type=Path)
    build.add_argument("--mapping", required=True, type=Path)
    build.add_argument("--config", default=Path("config.yaml"), type=Path)
    build.add_argument("--output", required=True, type=Path)
    build.add_argument("--preview-pages", help="Comma-separated 1-based pages and ranges, e.g. 1,3-5")
    build.add_argument("--limit", type=int, help="Process at most this many selected pages")

    inspect = subparsers.add_parser("inspect", help="Extract source label data without creating labels")
    inspect.add_argument("--input", required=True, type=Path)
    inspect.add_argument("--output", required=True, type=Path)
    inspect.add_argument("--config", default=Path("config.yaml"), type=Path)
    inspect.add_argument("--preview-pages", help="Comma-separated 1-based pages and ranges")
    inspect.add_argument("--limit", type=int)
    return parser


def _parse_pages(spec: str | None, page_count: int, limit: int | None) -> list[int]:
    if limit is not None and limit <= 0:
        raise ValueError("--limit must be greater than zero")
    if not spec:
        pages = list(range(1, page_count + 1))
    else:
        pages = []
        for part in spec.split(","):
            token = part.strip()
            if not token:
                continue
            if "-" in token:
                start_text, end_text = token.split("-", 1)
                start, end = int(start_text), int(end_text)
                if start > end:
                    raise ValueError(f"Invalid page range: {token}")
                pages.extend(range(start, end + 1))
            else:
                pages.append(int(token))
        pages = list(dict.fromkeys(pages))
    invalid = [page for page in pages if page < 1 or page > page_count]
    if invalid:
        raise ValueError(f"Page numbers outside 1..{page_count}: {invalid}")
    return pages[:limit] if limit is not None else pages


def _manifest_row(page: int, fnsku: str = "", title: str = "", asin: str = "", sku: str = "", status: str = "", output: str = "") -> dict[str, object]:
    return {"PAGE": page, "ASIN": asin, "FNSKU": fnsku, "TITLE": title, "SKU": sku, "STATUS": status, "OUTPUT_FILE": output}


def _run_inspect(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    rows: list[dict[str, object]] = []
    with pymupdf.open(args.input) as document:
        pages = _parse_pages(args.preview_pages, document.page_count, args.limit)
        for page_number in pages:
            item = inspect_page(document[page_number - 1], page_number, config.section("extract"))
            rows.append({
                "PAGE": item.page_number,
                "FNSKU": item.fnsku,
                "TITLE": item.title,
                "BARCODE_FOUND": str(item.barcode_found).lower(),
            })
    write_inspection(args.output, rows)
    found = sum(bool(row["FNSKU"]) for row in rows)
    barcodes = sum(row["BARCODE_FOUND"] == "true" for row in rows)
    print(f"Pages: {len(rows)}\nFNSKU found: {found}\nBarcode found: {barcodes}\nReport: {args.output}")
    return 0


def _reserve_filename(base: str, fnsku: str, used: set[str], strategy: str) -> tuple[str, bool]:
    primary = f"{base}.pdf"
    if primary.casefold() not in used:
        used.add(primary.casefold())
        return primary, False
    if strategy == "append_fnsku":
        alternate = f"{base}__{sanitize_filename(fnsku)}.pdf"
        if alternate.casefold() not in used:
            used.add(alternate.casefold())
            return alternate, True
    raise ValueError("OUTPUT_FILENAME_CONFLICT")


def _run_build(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    mapping = load_mapping(args.mapping)
    output_root = args.output
    labels_dir = output_root / "labels"
    reports_dir = output_root / "reports"
    rows: list[dict[str, object]] = []
    used_filenames: set[str] = set()

    with pymupdf.open(args.input) as document:
        pages = _parse_pages(args.preview_pages, document.page_count, args.limit)
        for page_number in pages:
            try:
                source = extract_page(document[page_number - 1], page_number, config.section("extract"))
            except PageExtractionError as exc:
                rows.append(_manifest_row(page_number, exc.fnsku, exc.title, status=exc.code))
                continue

            record = mapping.get(source.fnsku)
            if record is None:
                rows.append(_manifest_row(page_number, source.fnsku, source.title, status="MAPPING_NOT_FOUND"))
                continue
            base = sanitize_filename(record.sku)
            try:
                filename, duplicate = _reserve_filename(
                    base,
                    source.fnsku,
                    used_filenames,
                    config.section("output")["duplicate_filename_strategy"],
                )
            except ValueError:
                rows.append(_manifest_row(page_number, source.fnsku, source.title, record.asin, record.sku, "OUTPUT_FILENAME_CONFLICT"))
                continue
            try:
                render_label(document, source, record, labels_dir / filename, config)
            except (RenderError, OSError, RuntimeError) as exc:
                print(f"Page {page_number}: PDF write failed: {exc}", file=sys.stderr)
                rows.append(_manifest_row(page_number, source.fnsku, source.title, record.asin, record.sku, "PDF_WRITE_FAILED"))
                continue
            status = "FILENAME_DUPLICATE" if duplicate else "SUCCESS"
            rows.append(_manifest_row(page_number, source.fnsku, source.title, record.asin, record.sku, status, filename))

    reports = config.section("reports")
    if reports.get("manifest", True):
        write_manifest(reports_dir / "manifest.csv", rows)
    if reports.get("errors", True):
        write_errors(reports_dir / "errors.csv", rows)
    success = sum(row["STATUS"] in SUCCESS_STATUSES for row in rows)
    missing = sum(row["STATUS"] == "MAPPING_NOT_FOUND" for row in rows)
    barcode_errors = sum(row["STATUS"] == "BARCODE_NOT_FOUND" for row in rows)
    print(
        f"Pages: {len(rows)}\nSuccess: {success}\nFailed: {len(rows) - success}\n"
        f"Missing Mapping: {missing}\nBarcode Error: {barcode_errors}\nOutput: {output_root}"
    )
    return 0 if success == len(rows) else 1


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "inspect":
            return _run_inspect(args)
        return _run_build(args)
    except (ConfigError, MappingError, ValueError, OSError, pymupdf.FileDataError) as exc:
        code = getattr(exc, "code", "ERROR")
        print(f"{code}: {exc}", file=sys.stderr)
        return 2
