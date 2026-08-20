from __future__ import annotations

import re
from typing import Any

import pymupdf

from .barcode import detect_barcode
from .models import InspectionRecord, SourceLabel


class PageExtractionError(ValueError):
    def __init__(self, code: str, message: str, fnsku: str = "", title: str = ""):
        super().__init__(message)
        self.code = code
        self.fnsku = fnsku
        self.title = title


def _fnsku_candidates(page: pymupdf.Page, pattern: re.Pattern[str]) -> list[tuple[str, pymupdf.Rect]]:
    candidates: list[tuple[str, pymupdf.Rect]] = []
    seen: set[tuple[str, float, float]] = set()
    for word in page.get_text("words"):
        text = str(word[4]).strip()
        if pattern.fullmatch(text):
            key = (text, float(word[0]), float(word[1]))
            if key not in seen:
                seen.add(key)
                candidates.append((text, pymupdf.Rect(word[:4])))
    return candidates


def _extract_title(page: pymupdf.Page, fnsku_rect: pymupdf.Rect) -> str:
    words = [word for word in page.get_text("words") if float(word[1]) >= fnsku_rect.y1 - 0.25]
    words.sort(key=lambda word: (int(word[5]), int(word[6]), int(word[7]), float(word[0])))
    return " ".join(str(word[4]).strip() for word in words if str(word[4]).strip())


def extract_page(page: pymupdf.Page, page_number: int, extract_config: dict[str, Any]) -> SourceLabel:
    pattern = re.compile(str(extract_config["fnsku_regex"]))
    candidates = _fnsku_candidates(page, pattern)
    if not candidates:
        raise PageExtractionError("FNSKU_NOT_FOUND", f"Page {page_number}: FNSKU not found")
    if len(candidates) > 1:
        values = ", ".join(value for value, _ in candidates)
        raise PageExtractionError("FNSKU_AMBIGUOUS", f"Page {page_number}: multiple FNSKU candidates: {values}")
    fnsku, fnsku_rect = candidates[0]
    title = _extract_title(page, fnsku_rect)
    barcode = detect_barcode(page, fnsku_rect, extract_config)
    if barcode is None:
        raise PageExtractionError(
            "BARCODE_NOT_FOUND",
            f"Page {page_number}: barcode not found",
            fnsku=fnsku,
            title=title,
        )
    return SourceLabel(page_number, fnsku, title, fnsku_rect, barcode)


def inspect_page(page: pymupdf.Page, page_number: int, extract_config: dict[str, Any]) -> InspectionRecord:
    pattern = re.compile(str(extract_config["fnsku_regex"]))
    candidates = _fnsku_candidates(page, pattern)
    if len(candidates) != 1:
        return InspectionRecord(page_number, "", "", False)
    fnsku, fnsku_rect = candidates[0]
    title = _extract_title(page, fnsku_rect)
    barcode_found = detect_barcode(page, fnsku_rect, extract_config) is not None
    return InspectionRecord(page_number, fnsku, title, barcode_found)
