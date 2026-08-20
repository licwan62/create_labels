from __future__ import annotations

import csv
from pathlib import Path
from typing import Iterable

from openpyxl import load_workbook

from .models import MappingRecord


TEXT_FIELDS = ("MID", "LEFT", "RIGHT")


class MappingError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _normalise_row(row: dict[object, object]) -> dict[str, str]:
    clean: dict[str, str] = {}
    for key, value in row.items():
        if key is None:
            continue
        header = str(key).strip()
        clean[header] = "" if value is None else str(value).strip()
    return clean


def _csv_rows(path: Path) -> Iterable[dict[object, object]]:
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        yield from csv.DictReader(stream)


def _xlsx_rows(path: Path) -> Iterable[dict[object, object]]:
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


def load_mapping(path: str | Path) -> dict[str, MappingRecord]:
    mapping_path = Path(path)
    suffix = mapping_path.suffix.lower()
    if suffix == ".csv":
        rows = _csv_rows(mapping_path)
    elif suffix == ".xlsx":
        rows = _xlsx_rows(mapping_path)
    else:
        raise MappingError("UNSUPPORTED_MAPPING_FORMAT", "Mapping must be a .csv or .xlsx file")

    records: dict[str, MappingRecord] = {}
    mapping_format: str | None = None
    for row_number, raw_row in enumerate(rows, start=2):
        row = _normalise_row(raw_row)
        if mapping_format is None:
            if "FNSKU" in row and "SKU" in row:
                mapping_format = "fnsku"
            elif "ASIN" in row and "SKU_NAME" in row:
                mapping_format = "legacy"
            else:
                raise MappingError(
                    "MISSING_MAPPING_COLUMNS",
                    "Mapping requires ASIN,FNSKU,SKU,MID,LEFT,RIGHT "
                    "(legacy ASIN,SKU_NAME,MID,LEFT,RIGHT is also supported)",
                )
        missing_headers = [field for field in TEXT_FIELDS if field not in row]
        if missing_headers:
            raise MappingError("MISSING_MAPPING_COLUMNS", f"Missing mapping columns: {', '.join(missing_headers)}")
        if mapping_format == "fnsku":
            asin = row.get("ASIN", "")
            fnsku = row["FNSKU"]
            sku = row["SKU"]
        else:
            asin = ""
            fnsku = row["ASIN"]
            sku = row["SKU_NAME"]
        if not fnsku:
            raise MappingError("EMPTY_FNSKU", f"Empty FNSKU at row {row_number}")
        if not sku:
            raise MappingError("EMPTY_SKU", f"Empty SKU at row {row_number}")
        if fnsku in records:
            raise MappingError("DUPLICATE_FNSKU_MAPPING", f"Duplicate FNSKU {fnsku!r} at row {row_number}")
        records[fnsku] = MappingRecord(
            asin=asin,
            fnsku=fnsku,
            sku=sku,
            mid=row["MID"],
            left=row["LEFT"],
            right=row["RIGHT"],
        )
    return records
