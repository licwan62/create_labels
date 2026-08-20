from pathlib import Path

import pymupdf

from fba_label_tool.config import load_config
from fba_label_tool.extractor import extract_page
from fba_label_tool.models import MappingRecord
from fba_label_tool.renderer import MM_TO_PT, render_label


ROOT = Path(__file__).parents[1]


def test_rendered_label_has_expected_size_text_and_vector(tmp_path: Path) -> None:
    config = load_config(ROOT / "config.yaml")
    output = tmp_path / "label.pdf"
    mapping = MappingRecord("B0HFTEST01", "X00590Q623", "SKU", "Tozaroa Waterproof Car Cover", "New", "Made In China")
    with pymupdf.open(ROOT / "doc/input/production.pdf") as source_document:
        source = extract_page(source_document[0], 1, config.section("extract"))
        render_label(source_document, source, mapping, output, config)
    with pymupdf.open(output) as result:
        page = result[0]
        assert abs(page.rect.width / MM_TO_PT - 80) < 0.1
        assert abs(page.rect.height / MM_TO_PT - 35) < 0.1
        text = page.get_text("text")
        assert "X00590Q623" in text
        assert "Tozaroa Waterproof Car Cover" in text
        assert "Multi-Layer Car Cover Custom Fit" not in text
        assert page.get_drawings() or page.get_xobjects()
        barcode = page.get_drawings()[0]["rect"]
        assert abs(barcode.x0 / MM_TO_PT - 5.5) < 0.1
        assert abs(barcode.y0 / MM_TO_PT - 5.65) < 0.1
