from __future__ import annotations

import csv
from pathlib import Path
from typing import Iterable


MANIFEST_FIELDS = ("PAGE", "ASIN", "FNSKU", "TITLE", "SKU", "STATUS", "OUTPUT_FILE")
INSPECT_FIELDS = ("PAGE", "FNSKU", "TITLE", "BARCODE_FOUND")
SUCCESS_STATUSES = {"SUCCESS", "FILENAME_DUPLICATE"}


def _write_csv(path: Path, fields: tuple[str, ...], rows: Iterable[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def write_manifest(path: Path, rows: list[dict[str, object]]) -> None:
    _write_csv(path, MANIFEST_FIELDS, rows)


def write_errors(path: Path, rows: list[dict[str, object]]) -> None:
    failures = [row for row in rows if row["STATUS"] not in SUCCESS_STATUSES]
    _write_csv(path, MANIFEST_FIELDS, failures)


def write_inspection(path: Path, rows: list[dict[str, object]]) -> None:
    _write_csv(path, INSPECT_FIELDS, rows)
