#!/usr/bin/env python3
"""Standalone Amazon FBA label rebuilder with a Tkinter GUI.

This file intentionally contains the complete processing engine. It does not
import the repository's ``fba_label_tool`` package and can be distributed on
its own when PyMuPDF and openpyxl are installed. A PyInstaller build bundles
those dependencies into a single Windows executable.
"""

from __future__ import annotations

import csv
import json
import os
import queue
import re
import sys
import threading
import traceback
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

try:
    import pymupdf
    from openpyxl import load_workbook
except ImportError as exc:  # pragma: no cover - shown only on missing runtime deps
    root = tk.Tk()
    root.withdraw()
    messagebox.showerror(
        "缺少运行库",
        f"无法启动：{exc}\n\n请执行：\npython -m pip install PyMuPDF openpyxl",
    )
    raise SystemExit(1) from exc


APP_NAME = "FBA Label GUI"
APP_VERSION = "1.0.0"
MM_TO_PT = 72.0 / 25.4
SUCCESS_STATUSES = {"SUCCESS", "FILENAME_DUPLICATE"}
MANIFEST_FIELDS = ("PAGE", "ASIN", "FNSKU", "TITLE", "SKU", "STATUS", "OUTPUT_FILE")
INSPECT_FIELDS = ("PAGE", "FNSKU", "TITLE", "BARCODE_FOUND")

# Defaults copied from the current project config.yaml at release time.
DEFAULT_SETTINGS: dict[str, Any] = {
    "extract": {
        "fnsku_regex": r"^[A-Z0-9]{10}$",
        "barcode_fallback_crop_mm": "",
    },
    "output": {
        "page_size_mode": "fixed",
        "width_mm": 70.0,
        "height_mm": 25.0,
        "padding_mm": 1.0,
        "duplicate_filename_strategy": "append_fnsku",
    },
    "layout": {
        "barcode": {
            "x0_mm": 0.5,
            "y0_mm": 0.65,
            "x1_mm": 70.0,
            "y1_mm": 8.7,
            "allow_vertical_scale": True,
        },
        "fnsku": {
            "x_mm": 35.35,
            "baseline_y_mm": 13.04,
            "anchor": "center",
            "font": "helv",
            "font_size_pt": 10.0,
        },
        "mid": {
            "x_mm": 35.0,
            "baseline_y_mm": 16.2,
            "anchor": "center",
            "font": "helv",
            "font_size_pt": 5.5,
        },
        "left": {
            "x_mm": 5.92,
            "baseline_y_mm": 20.55,
            "anchor": "left",
            "font": "helv",
            "font_size_pt": 9.0,
        },
        "right": {
            "x_mm": 63.8,
            "baseline_y_mm": 20.55,
            "anchor": "right",
            "font": "helv",
            "font_size_pt": 9.0,
        },
    },
    "fonts": {"default_file": ""},
}


class ToolError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class CancelledError(RuntimeError):
    pass


@dataclass(frozen=True)
class BarcodeRegion:
    rect: pymupdf.Rect
    source_kind: str


@dataclass(frozen=True)
class SourceLabel:
    page_number: int
    fnsku: str
    title: str
    fnsku_rect: pymupdf.Rect
    barcode: BarcodeRegion


@dataclass(frozen=True)
class MappingRecord:
    asin: str
    fnsku: str
    sku: str
    mid: str
    left: str
    right: str


def mm_to_pt(value: float) -> float:
    return float(value) * MM_TO_PT


def sanitize_filename(value: str) -> str:
    clean = re.sub(r'[<>:"/\\|?*]', "_", value).rstrip(" .")
    if not clean:
        clean = "_"
    reserved = {"CON", "PRN", "AUX", "NUL"}
    reserved.update(f"COM{i}" for i in range(1, 10))
    reserved.update(f"LPT{i}" for i in range(1, 10))
    return f"_{clean}" if clean.upper() in reserved else clean


def normalise_row(row: dict[object, object]) -> dict[str, str]:
    return {
        str(key).strip(): "" if value is None else str(value).strip()
        for key, value in row.items()
        if key is not None
    }


def csv_rows(path: Path):
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        yield from csv.DictReader(stream)


def xlsx_rows(path: Path):
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        sheet = workbook.active
        iterator = sheet.iter_rows(values_only=True)
        headers = next(iterator, None)
        if headers is None:
            return
        for values in iterator:
            yield dict(zip(headers, values))
    finally:
        workbook.close()


def load_mapping(path: Path) -> dict[str, MappingRecord]:
    if path.suffix.lower() == ".csv":
        rows = csv_rows(path)
    elif path.suffix.lower() == ".xlsx":
        rows = xlsx_rows(path)
    else:
        raise ToolError("UNSUPPORTED_MAPPING_FORMAT", "映射文件必须为 CSV 或 XLSX")

    records: dict[str, MappingRecord] = {}
    mapping_format: str | None = None
    for row_number, raw in enumerate(rows, start=2):
        row = normalise_row(raw)
        if mapping_format is None:
            if "FNSKU" in row and "SKU" in row:
                mapping_format = "fnsku"
            elif "ASIN" in row and "SKU_NAME" in row:
                mapping_format = "legacy"
            else:
                raise ToolError(
                    "MISSING_MAPPING_COLUMNS",
                    "需要 ASIN,FNSKU,SKU,MID,LEFT,RIGHT；也兼容旧版 ASIN,SKU_NAME,MID,LEFT,RIGHT",
                )
        missing = [name for name in ("MID", "LEFT", "RIGHT") if name not in row]
        if missing:
            raise ToolError("MISSING_MAPPING_COLUMNS", f"缺少字段：{', '.join(missing)}")
        if mapping_format == "fnsku":
            asin, fnsku, sku = row.get("ASIN", ""), row["FNSKU"], row["SKU"]
        else:
            asin, fnsku, sku = "", row["ASIN"], row["SKU_NAME"]
        if not fnsku:
            raise ToolError("EMPTY_FNSKU", f"第 {row_number} 行 FNSKU 为空")
        if not sku:
            raise ToolError("EMPTY_SKU", f"第 {row_number} 行 SKU 为空")
        if fnsku in records:
            raise ToolError("DUPLICATE_FNSKU_MAPPING", f"第 {row_number} 行 FNSKU 重复：{fnsku}")
        records[fnsku] = MappingRecord(asin, fnsku, sku, row["MID"], row["LEFT"], row["RIGHT"])
    if not records:
        raise ToolError("EMPTY_MAPPING", "映射文件没有数据")
    return records


def fnsku_candidates(page: pymupdf.Page, pattern: re.Pattern[str]) -> list[tuple[str, pymupdf.Rect]]:
    result: list[tuple[str, pymupdf.Rect]] = []
    seen: set[tuple[str, float, float]] = set()
    for word in page.get_text("words"):
        text = str(word[4]).strip()
        if pattern.fullmatch(text):
            key = (text, float(word[0]), float(word[1]))
            if key not in seen:
                seen.add(key)
                result.append((text, pymupdf.Rect(word[:4])))
    return result


def extract_title(page: pymupdf.Page, fnsku_rect: pymupdf.Rect) -> str:
    words = [word for word in page.get_text("words") if float(word[1]) >= fnsku_rect.y1 - 0.25]
    words.sort(key=lambda word: (int(word[5]), int(word[6]), int(word[7]), float(word[0])))
    return " ".join(str(word[4]).strip() for word in words if str(word[4]).strip())


def barcode_candidate(rect: pymupdf.Rect, page: pymupdf.Page, fnsku_rect: pymupdf.Rect) -> bool:
    return (
        rect.y1 <= fnsku_rect.y0 + 1.0
        and rect.width > page.rect.width * 0.50
        and rect.height > page.rect.height * 0.10
    )


def detect_barcode(page: pymupdf.Page, fnsku_rect: pymupdf.Rect, settings: dict[str, Any]) -> BarcodeRegion | None:
    vectors = [
        pymupdf.Rect(item["rect"])
        for item in page.get_drawings()
        if item.get("rect") is not None
        and barcode_candidate(pymupdf.Rect(item["rect"]), page, fnsku_rect)
    ]
    if vectors:
        return BarcodeRegion(max(vectors, key=lambda rect: (rect.width, rect.get_area())), "vector")

    images: list[pymupdf.Rect] = []
    seen_xrefs: set[int] = set()
    for image in page.get_images(full=True):
        xref = int(image[0])
        if xref in seen_xrefs:
            continue
        seen_xrefs.add(xref)
        images.extend(
            rect for rect in page.get_image_rects(xref)
            if barcode_candidate(rect, page, fnsku_rect)
        )
    if images:
        return BarcodeRegion(max(images, key=lambda rect: (rect.width, rect.get_area())), "image")

    fallback_text = str(settings["extract"].get("barcode_fallback_crop_mm", "")).strip()
    if fallback_text:
        try:
            values = [float(value.strip()) for value in fallback_text.split(",")]
        except ValueError as exc:
            raise ToolError("INVALID_FALLBACK_CROP", "fallback crop 必须是 x0,y0,x1,y1") from exc
        if len(values) != 4:
            raise ToolError("INVALID_FALLBACK_CROP", "fallback crop 必须包含四个数值")
        rect = pymupdf.Rect(*(mm_to_pt(value) for value in values))
        if not rect.is_empty and page.rect.contains(rect):
            return BarcodeRegion(rect, "configured_fallback")
    return None


def inspect_source_page(page: pymupdf.Page, page_number: int, settings: dict[str, Any]) -> dict[str, object]:
    try:
        pattern = re.compile(settings["extract"]["fnsku_regex"])
    except re.error as exc:
        raise ToolError("INVALID_FNSKU_REGEX", f"FNSKU 正则无效：{exc}") from exc
    candidates = fnsku_candidates(page, pattern)
    if len(candidates) != 1:
        return {"PAGE": page_number, "FNSKU": "", "TITLE": "", "BARCODE_FOUND": "false"}
    fnsku, fnsku_rect = candidates[0]
    return {
        "PAGE": page_number,
        "FNSKU": fnsku,
        "TITLE": extract_title(page, fnsku_rect),
        "BARCODE_FOUND": str(detect_barcode(page, fnsku_rect, settings) is not None).lower(),
    }


def extract_source_page(page: pymupdf.Page, page_number: int, settings: dict[str, Any]) -> SourceLabel:
    try:
        pattern = re.compile(settings["extract"]["fnsku_regex"])
    except re.error as exc:
        raise ToolError("INVALID_FNSKU_REGEX", f"FNSKU 正则无效：{exc}") from exc
    candidates = fnsku_candidates(page, pattern)
    if not candidates:
        raise ToolError("FNSKU_NOT_FOUND", f"第 {page_number} 页没有找到 FNSKU")
    if len(candidates) > 1:
        raise ToolError("FNSKU_AMBIGUOUS", f"第 {page_number} 页有多个 FNSKU")
    fnsku, fnsku_rect = candidates[0]
    title = extract_title(page, fnsku_rect)
    barcode = detect_barcode(page, fnsku_rect, settings)
    if barcode is None:
        error = ToolError("BARCODE_NOT_FOUND", f"第 {page_number} 页没有找到条码")
        error.fnsku = fnsku  # type: ignore[attr-defined]
        error.title = title  # type: ignore[attr-defined]
        raise error
    return SourceLabel(page_number, fnsku, title, fnsku_rect, barcode)


def parse_pages(spec: str, page_count: int, limit: int | None) -> list[int]:
    if limit is not None and limit <= 0:
        raise ToolError("INVALID_LIMIT", "处理数量必须大于 0")
    if not spec.strip():
        pages = list(range(1, page_count + 1))
    else:
        pages: list[int] = []
        for part in spec.split(","):
            token = part.strip()
            if not token:
                continue
            try:
                if "-" in token:
                    start_text, end_text = token.split("-", 1)
                    start, end = int(start_text), int(end_text)
                    if start > end:
                        raise ValueError
                    pages.extend(range(start, end + 1))
                else:
                    pages.append(int(token))
            except ValueError as exc:
                raise ToolError("INVALID_PAGE_RANGE", f"页码格式无效：{token}") from exc
        pages = list(dict.fromkeys(pages))
    invalid = [page for page in pages if page < 1 or page > page_count]
    if invalid:
        raise ToolError("INVALID_PAGE_RANGE", f"页码超出 1-{page_count}：{invalid}")
    return pages[:limit] if limit else pages


def write_csv(path: Path, fields: tuple[str, ...], rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def font_details(page: pymupdf.Page, settings: dict[str, Any], requested: str):
    font_file = str(settings["fonts"].get("default_file", "")).strip()
    if font_file and requested in {"default", "helv"}:
        page.insert_font(fontname="custom_default", fontfile=font_file)
        return "custom_default", font_file, pymupdf.Font(fontfile=font_file)
    return ("helv" if requested == "default" else requested), None, None


def draw_text(
    page: pymupdf.Page,
    text: str,
    item: dict[str, Any],
    settings: dict[str, Any],
    padding_mm: float,
) -> None:
    if not text:
        return
    font_size = float(item["font_size_pt"])
    font_name, font_file, font_object = font_details(page, settings, str(item["font"]))
    if font_object:
        text_width = font_object.text_length(text, fontsize=font_size)
    else:
        text_width = pymupdf.get_text_length(text, fontname=font_name, fontsize=font_size)
    x = mm_to_pt(float(item["x_mm"]) + padding_mm)
    if item["anchor"] == "center":
        x -= text_width / 2
    elif item["anchor"] == "right":
        x -= text_width
    page.insert_text(
        pymupdf.Point(x, mm_to_pt(float(item["baseline_y_mm"]) + padding_mm)),
        text,
        fontname=font_name,
        fontfile=font_file,
        fontsize=font_size,
        color=(0, 0, 0),
        overlay=True,
    )


def output_page_size(settings: dict[str, Any], source_page: pymupdf.Page) -> tuple[float, float]:
    output = settings["output"]
    padding = mm_to_pt(float(output["padding_mm"])) * 2
    if output["page_size_mode"] == "source":
        return source_page.rect.width + padding, source_page.rect.height + padding
    return mm_to_pt(output["width_mm"]) + padding, mm_to_pt(output["height_mm"]) + padding


def verify_output(path: Path, source: SourceLabel, record: MappingRecord, settings: dict[str, Any]) -> None:
    with pymupdf.open(path) as document:
        if document.page_count != 1:
            raise ToolError("PDF_VERIFY_FAILED", "输出 PDF 不是单页")
        page = document[0]
        output = settings["output"]
        if output["page_size_mode"] == "fixed":
            expected_width = float(output["width_mm"]) + float(output["padding_mm"]) * 2
            expected_height = float(output["height_mm"]) + float(output["padding_mm"]) * 2
            width, height = page.rect.width / MM_TO_PT, page.rect.height / MM_TO_PT
            if abs(width - expected_width) > 0.1 or abs(height - expected_height) > 0.1:
                raise ToolError("PDF_VERIFY_FAILED", f"尺寸错误：{width:.2f} × {height:.2f} mm")
        final_text = page.get_text("text")
        for expected in (record.fnsku, record.mid, record.left, record.right):
            if expected and expected not in final_text:
                raise ToolError("PDF_VERIFY_FAILED", f"输出缺少文字：{expected}")
        if source.title and source.title in final_text:
            raise ToolError("PDF_VERIFY_FAILED", "商品标题被写入最终标签")
        if not page.get_drawings() and not page.get_images(full=True) and not page.get_xobjects():
            raise ToolError("PDF_VERIFY_FAILED", "输出中没有条码图形")


def render_label(
    source_document: pymupdf.Document,
    source: SourceLabel,
    record: MappingRecord,
    output_path: Path,
    settings: dict[str, Any],
) -> None:
    source_page = source_document[source.page_number - 1]
    width, height = output_page_size(settings, source_page)
    document = pymupdf.open()
    temp_path = output_path.with_name(f".{output_path.name}.tmp")
    try:
        page = document.new_page(width=width, height=height)
        padding = float(settings["output"]["padding_mm"])
        barcode = settings["layout"]["barcode"]
        target = pymupdf.Rect(
            mm_to_pt(float(barcode["x0_mm"]) + padding),
            mm_to_pt(float(barcode["y0_mm"]) + padding),
            mm_to_pt(float(barcode["x1_mm"]) + padding),
            mm_to_pt(float(barcode["y1_mm"]) + padding),
        )
        page.show_pdf_page(
            target,
            source_document,
            source.page_number - 1,
            clip=source.barcode.rect,
            keep_proportion=not bool(barcode["allow_vertical_scale"]),
            overlay=True,
        )
        layout = settings["layout"]
        draw_text(page, record.fnsku, layout["fnsku"], settings, padding)
        draw_text(page, record.mid, layout["mid"], settings, padding)
        draw_text(page, record.left, layout["left"], settings, padding)
        draw_text(page, record.right, layout["right"], settings, padding)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        document.save(temp_path, garbage=4, deflate=True)
    finally:
        document.close()
    try:
        verify_output(temp_path, source, record, settings)
        temp_path.replace(output_path)
    except Exception:
        if temp_path.exists():
            temp_path.unlink()
        raise


def reserve_filename(base: str, fnsku: str, used: set[str], strategy: str) -> tuple[str, bool]:
    primary = f"{base}.pdf"
    if primary.casefold() not in used:
        used.add(primary.casefold())
        return primary, False
    if strategy == "append_fnsku":
        alternate = f"{base}__{sanitize_filename(fnsku)}.pdf"
        if alternate.casefold() not in used:
            used.add(alternate.casefold())
            return alternate, True
    raise ToolError("OUTPUT_FILENAME_CONFLICT", f"输出文件名冲突：{base}")


def validate_settings(settings: dict[str, Any]) -> None:
    try:
        re.compile(settings["extract"]["fnsku_regex"])
        output = settings["output"]
        if output["page_size_mode"] not in {"fixed", "source"}:
            raise ValueError("页面尺寸模式无效")
        for field in ("width_mm", "height_mm"):
            if float(output[field]) <= 0:
                raise ValueError(f"{field} 必须大于 0")
        if float(output["padding_mm"]) < 0:
            raise ValueError("padding 必须大于或等于 0")
        barcode = settings["layout"]["barcode"]
        if float(barcode["x1_mm"]) <= float(barcode["x0_mm"]) or float(barcode["y1_mm"]) <= float(barcode["y0_mm"]):
            raise ValueError("条码区域宽高必须为正数")
        for name in ("fnsku", "mid", "left", "right"):
            item = settings["layout"][name]
            if item["anchor"] not in {"left", "center", "right"}:
                raise ValueError(f"{name} 对齐方式无效")
            if float(item["font_size_pt"]) <= 0:
                raise ValueError(f"{name} 字号必须大于 0")
        font_file = str(settings["fonts"].get("default_file", "")).strip()
        if font_file and not Path(font_file).is_file():
            raise ValueError("自定义字体文件不存在")
    except (KeyError, TypeError, ValueError, re.error) as exc:
        raise ToolError("INVALID_SETTINGS", f"设置无效：{exc}") from exc


ProgressCallback = Callable[[int, int, str], None]


def run_inspect(
    pdf_path: Path,
    output_root: Path,
    settings: dict[str, Any],
    page_spec: str = "",
    limit: int | None = None,
    progress: ProgressCallback | None = None,
    cancel: threading.Event | None = None,
) -> dict[str, int]:
    validate_settings(settings)
    rows: list[dict[str, object]] = []
    with pymupdf.open(pdf_path) as document:
        pages = parse_pages(page_spec, document.page_count, limit)
        for index, page_number in enumerate(pages, start=1):
            if cancel and cancel.is_set():
                raise CancelledError("操作已取消")
            rows.append(inspect_source_page(document[page_number - 1], page_number, settings))
            if progress:
                progress(index, len(pages), f"检查第 {page_number} 页")
    write_csv(output_root / "reports" / "extracted.csv", INSPECT_FIELDS, rows)
    return {
        "pages": len(rows),
        "fnsku_found": sum(bool(row["FNSKU"]) for row in rows),
        "barcode_found": sum(row["BARCODE_FOUND"] == "true" for row in rows),
    }


def run_build(
    pdf_path: Path,
    mapping_path: Path,
    output_root: Path,
    settings: dict[str, Any],
    page_spec: str = "",
    limit: int | None = None,
    progress: ProgressCallback | None = None,
    cancel: threading.Event | None = None,
) -> dict[str, int]:
    validate_settings(settings)
    mapping = load_mapping(mapping_path)
    rows: list[dict[str, object]] = []
    used: set[str] = set()
    with pymupdf.open(pdf_path) as document:
        pages = parse_pages(page_spec, document.page_count, limit)
        for index, page_number in enumerate(pages, start=1):
            if cancel and cancel.is_set():
                raise CancelledError("操作已取消")
            fnsku = title = ""
            try:
                source = extract_source_page(document[page_number - 1], page_number, settings)
                fnsku, title = source.fnsku, source.title
                record = mapping.get(fnsku)
                if record is None:
                    raise ToolError("MAPPING_NOT_FOUND", f"FNSKU 没有映射：{fnsku}")
                filename, duplicate = reserve_filename(
                    sanitize_filename(record.sku),
                    fnsku,
                    used,
                    settings["output"]["duplicate_filename_strategy"],
                )
                render_label(document, source, record, output_root / "labels" / filename, settings)
                rows.append({
                    "PAGE": page_number,
                    "ASIN": record.asin,
                    "FNSKU": fnsku,
                    "TITLE": title,
                    "SKU": record.sku,
                    "STATUS": "FILENAME_DUPLICATE" if duplicate else "SUCCESS",
                    "OUTPUT_FILE": filename,
                })
            except ToolError as exc:
                fnsku = getattr(exc, "fnsku", fnsku)
                title = getattr(exc, "title", title)
                rows.append({
                    "PAGE": page_number,
                    "ASIN": "",
                    "FNSKU": fnsku,
                    "TITLE": title,
                    "SKU": "",
                    "STATUS": exc.code,
                    "OUTPUT_FILE": "",
                })
            except Exception:
                rows.append({
                    "PAGE": page_number,
                    "ASIN": "",
                    "FNSKU": fnsku,
                    "TITLE": title,
                    "SKU": "",
                    "STATUS": "PDF_WRITE_FAILED",
                    "OUTPUT_FILE": "",
                })
            if progress:
                progress(index, len(pages), f"处理第 {page_number} 页")

    write_csv(output_root / "reports" / "manifest.csv", MANIFEST_FIELDS, rows)
    write_csv(
        output_root / "reports" / "errors.csv",
        MANIFEST_FIELDS,
        [row for row in rows if row["STATUS"] not in SUCCESS_STATUSES],
    )
    success = sum(row["STATUS"] in SUCCESS_STATUSES for row in rows)
    return {
        "pages": len(rows),
        "success": success,
        "failed": len(rows) - success,
        "missing_mapping": sum(row["STATUS"] == "MAPPING_NOT_FOUND" for row in rows),
        "barcode_error": sum(row["STATUS"] == "BARCODE_NOT_FOUND" for row in rows),
    }


class ScrollableFrame(ttk.Frame):
    def __init__(self, master: tk.Misc):
        super().__init__(master)
        canvas = tk.Canvas(self, highlightthickness=0)
        scrollbar = ttk.Scrollbar(self, orient="vertical", command=canvas.yview)
        self.body = ttk.Frame(canvas, padding=(8, 6, 18, 16))
        window = canvas.create_window((0, 0), window=self.body, anchor="nw")
        canvas.configure(yscrollcommand=scrollbar.set)
        self.body.bind("<Configure>", lambda _event: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda event: canvas.itemconfigure(window, width=event.width))
        canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        canvas.bind_all("<MouseWheel>", lambda event: canvas.yview_scroll(int(-event.delta / 120), "units"))


class LabelGui(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"{APP_NAME} {APP_VERSION}")
        self.geometry("980x760")
        self.minsize(860, 650)
        self.option_add("*Font", ("Microsoft YaHei UI", 9))
        self.event_queue: queue.Queue[tuple[str, Any]] = queue.Queue()
        self.cancel_event = threading.Event()
        self.running = False

        self.pdf_var = tk.StringVar()
        self.mapping_var = tk.StringVar()
        self.output_var = tk.StringVar(value=str(Path.cwd() / "output_gui"))
        self.pages_var = tk.StringVar()
        self.limit_var = tk.StringVar()
        self.settings_vars: dict[str, tk.Variable] = {}

        self._build_ui()
        self.restore_defaults()
        self.after(100, self._poll_events)

    def _build_ui(self):
        outer = ttk.Frame(self, padding=12)
        outer.pack(fill="both", expand=True)
        header = ttk.Frame(outer)
        header.pack(fill="x", pady=(0, 10))
        ttk.Label(header, text=APP_NAME, font=("Microsoft YaHei UI", 17, "bold")).pack(side="left")
        ttk.Label(header, text="矢量条码保留 · FNSKU → SKU", foreground="#52606d").pack(side="left", padx=14, pady=(8, 0))

        self.notebook = ttk.Notebook(outer)
        self.notebook.pack(fill="both", expand=True)
        task_tab = ttk.Frame(self.notebook, padding=14)
        settings_tab = ScrollableFrame(self.notebook)
        self.notebook.add(task_tab, text="  任务  ")
        self.notebook.add(settings_tab, text="  设置  ")
        self._build_task_tab(task_tab)
        self._build_settings_tab(settings_tab.body)

    def _path_row(self, parent, row: int, title: str, variable: tk.StringVar, command, button_text="浏览…"):
        ttk.Label(parent, text=title, width=12).grid(row=row, column=0, sticky="w", padx=(0, 8), pady=5)
        ttk.Entry(parent, textvariable=variable).grid(row=row, column=1, sticky="ew", pady=5)
        ttk.Button(parent, text=button_text, command=command, width=10).grid(row=row, column=2, padx=(8, 0), pady=5)

    def _build_task_tab(self, tab: ttk.Frame):
        files = ttk.LabelFrame(tab, text="输入与输出", padding=12)
        files.pack(fill="x")
        files.columnconfigure(1, weight=1)
        self._path_row(files, 0, "源 PDF", self.pdf_var, self.browse_pdf)
        self._path_row(files, 1, "映射文件", self.mapping_var, self.browse_mapping)
        self._path_row(files, 2, "输出目录", self.output_var, self.browse_output)

        selection = ttk.LabelFrame(tab, text="处理范围（可选）", padding=12)
        selection.pack(fill="x", pady=10)
        ttk.Label(selection, text="指定页码").grid(row=0, column=0, sticky="w")
        ttk.Entry(selection, textvariable=self.pages_var, width=28).grid(row=0, column=1, padx=(8, 20), sticky="w")
        ttk.Label(selection, text="例如 1,3-5；留空表示全部").grid(row=0, column=2, sticky="w")
        ttk.Label(selection, text="最多处理").grid(row=1, column=0, sticky="w", pady=(8, 0))
        ttk.Entry(selection, textvariable=self.limit_var, width=12).grid(row=1, column=1, padx=(8, 20), pady=(8, 0), sticky="w")
        ttk.Label(selection, text="留空表示不限").grid(row=1, column=2, pady=(8, 0), sticky="w")

        actions = ttk.Frame(tab)
        actions.pack(fill="x", pady=(2, 10))
        self.inspect_button = ttk.Button(actions, text="仅检查 PDF", command=lambda: self.start_job("inspect"))
        self.inspect_button.pack(side="left")
        self.build_button = ttk.Button(actions, text="生成标签", command=lambda: self.start_job("build"))
        self.build_button.pack(side="left", padx=8)
        self.cancel_button = ttk.Button(actions, text="取消", command=self.cancel_job, state="disabled")
        self.cancel_button.pack(side="left")
        ttk.Button(actions, text="打开输出目录", command=self.open_output).pack(side="right")

        progress_frame = ttk.Frame(tab)
        progress_frame.pack(fill="x")
        self.progress = ttk.Progressbar(progress_frame, mode="determinate")
        self.progress.pack(side="left", fill="x", expand=True)
        self.progress_label = ttk.Label(progress_frame, text="就绪", width=24, anchor="e")
        self.progress_label.pack(side="right", padx=(10, 0))

        log_frame = ttk.LabelFrame(tab, text="运行日志", padding=6)
        log_frame.pack(fill="both", expand=True, pady=(10, 0))
        self.log_text = tk.Text(log_frame, height=14, wrap="word", state="disabled", bg="#fbfbfb")
        log_scroll = ttk.Scrollbar(log_frame, command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=log_scroll.set)
        self.log_text.pack(side="left", fill="both", expand=True)
        log_scroll.pack(side="right", fill="y")

    def _variable(self, key: str, kind: str = "str") -> tk.Variable:
        variable: tk.Variable
        if kind == "bool":
            variable = tk.BooleanVar()
        else:
            variable = tk.StringVar()
        self.settings_vars[key] = variable
        return variable

    def _number_entry(self, parent, row, column, label, key, width=10):
        ttk.Label(parent, text=label).grid(row=row, column=column, sticky="w", padx=(0, 5), pady=4)
        ttk.Entry(parent, textvariable=self._variable(key), width=width).grid(row=row, column=column + 1, sticky="w", padx=(0, 14), pady=4)

    def _build_settings_tab(self, parent: ttk.Frame):
        output = ttk.LabelFrame(parent, text="成品页面", padding=10)
        output.pack(fill="x", pady=(0, 8))
        ttk.Label(output, text="尺寸模式").grid(row=0, column=0, sticky="w", padx=(0, 5), pady=4)
        ttk.Combobox(output, textvariable=self._variable("output.page_size_mode"), values=("fixed", "source"), state="readonly", width=12).grid(row=0, column=1, sticky="w", padx=(0, 14))
        self._number_entry(output, 0, 2, "内容宽 mm", "output.width_mm")
        self._number_entry(output, 0, 4, "内容高 mm", "output.height_mm")
        self._number_entry(output, 1, 0, "四周 padding mm", "output.padding_mm")
        ttk.Label(output, text="重名策略").grid(row=1, column=2, sticky="w", padx=(0, 5), pady=4)
        ttk.Combobox(output, textvariable=self._variable("output.duplicate_filename_strategy"), values=("append_fnsku", "error"), state="readonly", width=14).grid(row=1, column=3, sticky="w")

        extract = ttk.LabelFrame(parent, text="识别", padding=10)
        extract.pack(fill="x", pady=8)
        ttk.Label(extract, text="FNSKU 正则").grid(row=0, column=0, sticky="w", padx=(0, 5), pady=4)
        ttk.Entry(extract, textvariable=self._variable("extract.fnsku_regex"), width=28).grid(row=0, column=1, sticky="w", padx=(0, 18))
        ttk.Label(extract, text="fallback crop mm").grid(row=0, column=2, sticky="w", padx=(0, 5))
        ttk.Entry(extract, textvariable=self._variable("extract.barcode_fallback_crop_mm"), width=25).grid(row=0, column=3, sticky="w")
        ttk.Label(extract, text="格式：x0,y0,x1,y1；通常留空", foreground="#66788a").grid(row=1, column=2, columnspan=2, sticky="w")

        barcode = ttk.LabelFrame(parent, text="条码目标区域（相对于内容区，mm）", padding=10)
        barcode.pack(fill="x", pady=8)
        self._number_entry(barcode, 0, 0, "x0", "layout.barcode.x0_mm")
        self._number_entry(barcode, 0, 2, "y0", "layout.barcode.y0_mm")
        self._number_entry(barcode, 0, 4, "x1", "layout.barcode.x1_mm")
        self._number_entry(barcode, 0, 6, "y1", "layout.barcode.y1_mm")
        ttk.Checkbutton(barcode, text="允许纵向缩放", variable=self._variable("layout.barcode.allow_vertical_scale", "bool")).grid(row=1, column=0, columnspan=3, sticky="w", pady=(5, 0))

        text_frame = ttk.LabelFrame(parent, text="文字布局（x / baseline 单位 mm，字号单位 pt）", padding=10)
        text_frame.pack(fill="x", pady=8)
        headers = ("项目", "x", "baseline", "字号", "对齐", "字体")
        for column, header in enumerate(headers):
            ttk.Label(text_frame, text=header, foreground="#52606d").grid(row=0, column=column, sticky="w", padx=(0, 10), pady=(0, 5))
        names = (("fnsku", "FNSKU"), ("mid", "MID"), ("left", "LEFT"), ("right", "RIGHT"))
        for row, (key, title) in enumerate(names, start=1):
            ttk.Label(text_frame, text=title, width=8).grid(row=row, column=0, sticky="w", pady=3)
            ttk.Entry(text_frame, textvariable=self._variable(f"layout.{key}.x_mm"), width=10).grid(row=row, column=1, sticky="w", padx=(0, 10))
            ttk.Entry(text_frame, textvariable=self._variable(f"layout.{key}.baseline_y_mm"), width=10).grid(row=row, column=2, sticky="w", padx=(0, 10))
            ttk.Entry(text_frame, textvariable=self._variable(f"layout.{key}.font_size_pt"), width=10).grid(row=row, column=3, sticky="w", padx=(0, 10))
            ttk.Combobox(text_frame, textvariable=self._variable(f"layout.{key}.anchor"), values=("left", "center", "right"), state="readonly", width=10).grid(row=row, column=4, sticky="w", padx=(0, 10))
            ttk.Entry(text_frame, textvariable=self._variable(f"layout.{key}.font"), width=10).grid(row=row, column=5, sticky="w")

        font = ttk.LabelFrame(parent, text="可选字体", padding=10)
        font.pack(fill="x", pady=8)
        font.columnconfigure(1, weight=1)
        ttk.Label(font, text="字体文件").grid(row=0, column=0, sticky="w", padx=(0, 8))
        ttk.Entry(font, textvariable=self._variable("fonts.default_file")).grid(row=0, column=1, sticky="ew")
        ttk.Button(font, text="浏览…", command=self.browse_font).grid(row=0, column=2, padx=(8, 0))

        buttons = ttk.Frame(parent)
        buttons.pack(fill="x", pady=(8, 4))
        ttk.Button(buttons, text="恢复当前默认值", command=self.restore_defaults).pack(side="left")
        ttk.Button(buttons, text="导入设置…", command=self.load_settings_file).pack(side="left", padx=8)
        ttk.Button(buttons, text="导出设置…", command=self.save_settings_file).pack(side="left")

    def browse_pdf(self):
        path = filedialog.askopenfilename(title="选择 FBA PDF", filetypes=(("PDF", "*.pdf"), ("所有文件", "*.*")))
        if path:
            self.pdf_var.set(path)
            if not self.output_var.get().strip():
                self.output_var.set(str(Path(path).parent / "output_gui"))

    def browse_mapping(self):
        path = filedialog.askopenfilename(title="选择映射文件", filetypes=(("映射文件", "*.csv *.xlsx"), ("CSV", "*.csv"), ("Excel", "*.xlsx")))
        if path:
            self.mapping_var.set(path)

    def browse_output(self):
        path = filedialog.askdirectory(title="选择输出目录")
        if path:
            self.output_var.set(path)

    def browse_font(self):
        path = filedialog.askopenfilename(title="选择字体", filetypes=(("字体", "*.ttf *.otf *.ttc"), ("所有文件", "*.*")))
        if path:
            self.settings_vars["fonts.default_file"].set(path)

    @staticmethod
    def _flatten(data: dict[str, Any], prefix="") -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in data.items():
            full = f"{prefix}.{key}" if prefix else key
            if isinstance(value, dict):
                result.update(LabelGui._flatten(value, full))
            else:
                result[full] = value
        return result

    def restore_defaults(self):
        for key, value in self._flatten(DEFAULT_SETTINGS).items():
            if key in self.settings_vars:
                self.settings_vars[key].set(value)

    def collect_settings(self) -> dict[str, Any]:
        def number(key: str) -> float:
            try:
                return float(str(self.settings_vars[key].get()).strip())
            except ValueError as exc:
                raise ToolError("INVALID_SETTINGS", f"{key} 必须是数字") from exc

        settings: dict[str, Any] = {
            "extract": {
                "fnsku_regex": str(self.settings_vars["extract.fnsku_regex"].get()).strip(),
                "barcode_fallback_crop_mm": str(self.settings_vars["extract.barcode_fallback_crop_mm"].get()).strip(),
            },
            "output": {
                "page_size_mode": self.settings_vars["output.page_size_mode"].get(),
                "width_mm": number("output.width_mm"),
                "height_mm": number("output.height_mm"),
                "padding_mm": number("output.padding_mm"),
                "duplicate_filename_strategy": self.settings_vars["output.duplicate_filename_strategy"].get(),
            },
            "layout": {
                "barcode": {
                    "x0_mm": number("layout.barcode.x0_mm"),
                    "y0_mm": number("layout.barcode.y0_mm"),
                    "x1_mm": number("layout.barcode.x1_mm"),
                    "y1_mm": number("layout.barcode.y1_mm"),
                    "allow_vertical_scale": bool(self.settings_vars["layout.barcode.allow_vertical_scale"].get()),
                },
            },
            "fonts": {"default_file": str(self.settings_vars["fonts.default_file"].get()).strip()},
        }
        for name in ("fnsku", "mid", "left", "right"):
            settings["layout"][name] = {
                "x_mm": number(f"layout.{name}.x_mm"),
                "baseline_y_mm": number(f"layout.{name}.baseline_y_mm"),
                "font_size_pt": number(f"layout.{name}.font_size_pt"),
                "anchor": self.settings_vars[f"layout.{name}.anchor"].get(),
                "font": str(self.settings_vars[f"layout.{name}.font"].get()).strip(),
            }
        validate_settings(settings)
        return settings

    def apply_settings(self, settings: dict[str, Any]):
        flattened = self._flatten(settings)
        missing = [key for key in self.settings_vars if key not in flattened]
        if missing:
            raise ToolError("INVALID_SETTINGS", f"设置文件缺少：{', '.join(missing)}")
        for key, variable in self.settings_vars.items():
            variable.set(flattened[key])
        self.collect_settings()

    def load_settings_file(self):
        path = filedialog.askopenfilename(title="导入 GUI 设置", filetypes=(("JSON", "*.json"),))
        if not path:
            return
        try:
            self.apply_settings(json.loads(Path(path).read_text(encoding="utf-8")))
        except Exception as exc:
            messagebox.showerror("导入失败", str(exc))

    def save_settings_file(self):
        try:
            settings = self.collect_settings()
        except ToolError as exc:
            messagebox.showerror("设置无效", str(exc))
            return
        path = filedialog.asksaveasfilename(title="导出 GUI 设置", defaultextension=".json", filetypes=(("JSON", "*.json"),))
        if path:
            Path(path).write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding="utf-8")

    def _limit(self) -> int | None:
        value = self.limit_var.get().strip()
        if not value:
            return None
        try:
            return int(value)
        except ValueError as exc:
            raise ToolError("INVALID_LIMIT", "最多处理必须是整数") from exc

    def start_job(self, mode: str):
        if self.running:
            return
        try:
            pdf_path = Path(self.pdf_var.get().strip())
            mapping_path = Path(self.mapping_var.get().strip()) if self.mapping_var.get().strip() else None
            output_root = Path(self.output_var.get().strip())
            if not pdf_path.is_file():
                raise ToolError("INPUT_NOT_FOUND", "请选择有效的源 PDF")
            if mode == "build" and (mapping_path is None or not mapping_path.is_file()):
                raise ToolError("MAPPING_NOT_FOUND", "请选择有效的 CSV/XLSX 映射文件")
            if not str(output_root):
                raise ToolError("OUTPUT_NOT_FOUND", "请选择输出目录")
            settings = self.collect_settings()
            limit = self._limit()
            pages = self.pages_var.get().strip()
        except ToolError as exc:
            messagebox.showerror("无法开始", str(exc))
            return

        self.running = True
        self.cancel_event.clear()
        self.progress.configure(value=0, maximum=1)
        self.progress_label.configure(text="准备中…")
        self.inspect_button.configure(state="disabled")
        self.build_button.configure(state="disabled")
        self.cancel_button.configure(state="normal")
        self.log("开始检查 PDF" if mode == "inspect" else "开始生成标签")

        def progress(current: int, total: int, text: str):
            self.event_queue.put(("progress", (current, total, text)))

        def worker():
            try:
                if mode == "inspect":
                    result = run_inspect(pdf_path, output_root, settings, pages, limit, progress, self.cancel_event)
                else:
                    result = run_build(pdf_path, mapping_path, output_root, settings, pages, limit, progress, self.cancel_event)  # type: ignore[arg-type]
                self.event_queue.put(("done", (mode, result, output_root)))
            except CancelledError as exc:
                self.event_queue.put(("cancelled", str(exc)))
            except Exception as exc:
                self.event_queue.put(("error", (str(exc), traceback.format_exc())))

        threading.Thread(target=worker, daemon=True).start()

    def cancel_job(self):
        if self.running:
            self.cancel_event.set()
            self.progress_label.configure(text="正在取消…")

    def _finish_job(self):
        self.running = False
        self.inspect_button.configure(state="normal")
        self.build_button.configure(state="normal")
        self.cancel_button.configure(state="disabled")

    def _poll_events(self):
        try:
            while True:
                event, payload = self.event_queue.get_nowait()
                if event == "progress":
                    current, total, text = payload
                    self.progress.configure(maximum=max(total, 1), value=current)
                    self.progress_label.configure(text=f"{text}  {current}/{total}")
                elif event == "done":
                    mode, result, output_root = payload
                    self._finish_job()
                    self.progress_label.configure(text="完成")
                    if mode == "inspect":
                        summary = f"检查完成：{result['pages']} 页，FNSKU {result['fnsku_found']}，条码 {result['barcode_found']}"
                    else:
                        summary = f"生成完成：{result['success']}/{result['pages']} 成功，{result['failed']} 失败"
                    self.log(summary)
                    messagebox.showinfo("完成", f"{summary}\n\n输出目录：\n{output_root}")
                elif event == "cancelled":
                    self._finish_job()
                    self.progress_label.configure(text="已取消")
                    self.log(str(payload))
                elif event == "error":
                    self._finish_job()
                    message, details = payload
                    self.progress_label.configure(text="失败")
                    self.log(details)
                    messagebox.showerror("运行失败", message)
        except queue.Empty:
            pass
        self.after(100, self._poll_events)

    def log(self, text: str):
        self.log_text.configure(state="normal")
        self.log_text.insert("end", text.rstrip() + "\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def open_output(self):
        path = Path(self.output_var.get().strip())
        path.mkdir(parents=True, exist_ok=True)
        try:
            os.startfile(path)  # type: ignore[attr-defined]
        except (AttributeError, OSError) as exc:
            messagebox.showerror("无法打开目录", str(exc))


def enable_windows_dpi_awareness():
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass


def main() -> int:
    enable_windows_dpi_awareness()
    app = LabelGui()
    app.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

