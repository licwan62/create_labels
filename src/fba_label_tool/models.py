from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pymupdf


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


@dataclass(frozen=True)
class OutputLabel:
    source: SourceLabel
    mapping: MappingRecord
    output_path: Path


@dataclass(frozen=True)
class InspectionRecord:
    page_number: int
    fnsku: str
    title: str
    barcode_found: bool
