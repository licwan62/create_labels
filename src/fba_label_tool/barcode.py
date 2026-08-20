from __future__ import annotations

from typing import Any

import pymupdf

from .models import BarcodeRegion


MM_TO_PT = 72.0 / 25.4


def _is_candidate(rect: pymupdf.Rect, page: pymupdf.Page, fnsku_rect: pymupdf.Rect) -> bool:
    return (
        rect.y1 <= fnsku_rect.y0 + 1.0
        and rect.width > page.rect.width * 0.50
        and rect.height > page.rect.height * 0.10
    )


def _best(rects: list[pymupdf.Rect]) -> pymupdf.Rect | None:
    if not rects:
        return None
    return max(rects, key=lambda rect: (rect.width, rect.get_area()))


def detect_barcode(page: pymupdf.Page, fnsku_rect: pymupdf.Rect, extract_config: dict[str, Any]) -> BarcodeRegion | None:
    vector_rects = [
        pymupdf.Rect(drawing["rect"])
        for drawing in page.get_drawings()
        if drawing.get("rect") is not None and _is_candidate(pymupdf.Rect(drawing["rect"]), page, fnsku_rect)
    ]
    vector = _best(vector_rects)
    if vector is not None:
        return BarcodeRegion(vector, "vector")

    image_rects: list[pymupdf.Rect] = []
    seen_xrefs: set[int] = set()
    for image in page.get_images(full=True):
        xref = int(image[0])
        if xref in seen_xrefs:
            continue
        seen_xrefs.add(xref)
        for rect in page.get_image_rects(xref):
            if _is_candidate(rect, page, fnsku_rect):
                image_rects.append(rect)
    image = _best(image_rects)
    if image is not None:
        return BarcodeRegion(image, "image")

    fallback = extract_config.get("barcode_fallback_crop_mm")
    if fallback is not None:
        rect = pymupdf.Rect(*(float(value) * MM_TO_PT for value in fallback))
        if not rect.is_empty and page.rect.contains(rect):
            return BarcodeRegion(rect, "configured_fallback")
    return None
