from __future__ import annotations

from pathlib import Path
from typing import Any

import pymupdf

from .config import AppConfig
from .models import MappingRecord, SourceLabel


MM_TO_PT = 72.0 / 25.4


class RenderError(RuntimeError):
    pass


def mm_to_pt(value: float) -> float:
    return float(value) * MM_TO_PT


def _font_details(page: pymupdf.Page, config: AppConfig, requested_name: str) -> tuple[str, str | None, pymupdf.Font | None]:
    default = config.section("fonts")["default"]
    font_file = default.get("file") if requested_name in {"default", default.get("name")} else None
    font_name = str(default.get("name", "helv")) if requested_name == "default" else requested_name
    if font_file:
        resource_name = "custom_default"
        page.insert_font(fontname=resource_name, fontfile=font_file)
        return resource_name, str(font_file), pymupdf.Font(fontfile=font_file)
    return font_name, None, None


def draw_text(
    page: pymupdf.Page,
    text: str,
    item: dict[str, Any],
    config: AppConfig,
    offset_mm: float = 0.0,
) -> None:
    if not text:
        return
    font_size = float(item["font_size_pt"])
    font_name, font_file, font_object = _font_details(page, config, str(item["font"]))
    if font_object is not None:
        text_width = font_object.text_length(text, fontsize=font_size)
    else:
        text_width = pymupdf.get_text_length(text, fontname=font_name, fontsize=font_size)
    x = mm_to_pt(float(item["x_mm"]) + offset_mm)
    anchor = item["anchor"]
    if anchor == "center":
        x -= text_width / 2
    elif anchor == "right":
        x -= text_width
    page.insert_text(
        pymupdf.Point(x, mm_to_pt(float(item["baseline_y_mm"]) + offset_mm)),
        text,
        fontname=font_name,
        fontfile=font_file,
        fontsize=font_size,
        color=(0, 0, 0),
        overlay=True,
    )


def _target_page_size(config: AppConfig, source_page: pymupdf.Page) -> tuple[float, float]:
    output = config.section("output")
    padding = mm_to_pt(output["padding_mm"]) * 2
    if output["page_size_mode"] == "source":
        return source_page.rect.width + padding, source_page.rect.height + padding
    return mm_to_pt(output["width_mm"]) + padding, mm_to_pt(output["height_mm"]) + padding


def verify_output(path: Path, source: SourceLabel, mapping: MappingRecord, config: AppConfig) -> None:
    output = config.section("output")
    with pymupdf.open(path) as document:
        if document.page_count != 1:
            raise RenderError("Output must contain exactly one page")
        page = document[0]
        if output["page_size_mode"] == "fixed":
            width_mm = page.rect.width / MM_TO_PT
            height_mm = page.rect.height / MM_TO_PT
            padding = float(output["padding_mm"]) * 2
            expected_width = float(output["width_mm"]) + padding
            expected_height = float(output["height_mm"]) + padding
            if abs(width_mm - expected_width) > 0.1 or abs(height_mm - expected_height) > 0.1:
                raise RenderError(f"Unexpected page size: {width_mm:.2f} x {height_mm:.2f} mm")
        final_text = page.get_text("text")
        for expected in (mapping.fnsku, mapping.mid, mapping.left, mapping.right):
            if expected and expected not in final_text:
                raise RenderError(f"Expected text missing from output: {expected!r}")
        if source.title and source.title in final_text:
            raise RenderError("Source product title leaked into final label")
        if not page.get_drawings() and not page.get_images(full=True) and not page.get_xobjects():
            raise RenderError("No barcode graphics found in output")


def render_label(
    source_document: pymupdf.Document,
    source: SourceLabel,
    mapping: MappingRecord,
    output_path: Path,
    config: AppConfig,
) -> None:
    source_page = source_document[source.page_number - 1]
    width, height = _target_page_size(config, source_page)
    document = pymupdf.open()
    temp_path = output_path.with_name(f".{output_path.name}.tmp")
    try:
        page = document.new_page(width=width, height=height)
        padding_mm = float(config.section("output")["padding_mm"])
        barcode_layout = config.section("layout")["barcode"]
        target_rect = pymupdf.Rect(
            mm_to_pt(barcode_layout["x0_mm"] + padding_mm),
            mm_to_pt(barcode_layout["y0_mm"] + padding_mm),
            mm_to_pt(barcode_layout["x1_mm"] + padding_mm),
            mm_to_pt(barcode_layout["y1_mm"] + padding_mm),
        )
        allow_vertical_scale = bool(barcode_layout.get("allow_vertical_scale", True))
        page.show_pdf_page(
            target_rect,
            source_document,
            source.page_number - 1,
            clip=source.barcode.rect,
            keep_proportion=not allow_vertical_scale,
            overlay=True,
        )
        layout = config.section("layout")
        draw_text(page, mapping.fnsku, layout["fnsku"], config, padding_mm)
        draw_text(page, mapping.mid, layout["mid"], config, padding_mm)
        draw_text(page, mapping.left, layout["left"], config, padding_mm)
        draw_text(page, mapping.right, layout["right"], config, padding_mm)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        document.save(temp_path, garbage=4, deflate=True)
    except Exception as exc:
        raise RenderError(str(exc)) from exc
    finally:
        document.close()

    try:
        verify_output(temp_path, source, mapping, config)
        temp_path.replace(output_path)
    except Exception:
        if temp_path.exists():
            temp_path.unlink()
        raise
