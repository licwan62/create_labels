from pathlib import Path

import pymupdf

from fba_label_tool.config import load_config
from fba_label_tool.extractor import extract_page, inspect_page


ROOT = Path(__file__).parents[1]


def test_extracts_page_one_from_production_pdf() -> None:
    config = load_config(ROOT / "config.yaml")
    with pymupdf.open(ROOT / "doc/input/production.pdf") as document:
        label = extract_page(document[0], 1, config.section("extract"))
    assert label.fnsku == "X00590Q623"
    assert "Multi-Layer Car Cover" in label.title
    assert label.barcode.source_kind == "vector"
    assert label.barcode.rect.width > 200


def test_all_sample_pages_have_fnsku_and_barcode() -> None:
    config = load_config(ROOT / "config.yaml")
    with pymupdf.open(ROOT / "doc/input/production.pdf") as document:
        records = [inspect_page(page, index + 1, config.section("extract")) for index, page in enumerate(document)]
    assert len(records) == 106
    assert all(record.fnsku for record in records)
    assert all(record.barcode_found for record in records)
