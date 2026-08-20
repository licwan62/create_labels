from pathlib import Path

import pytest
from openpyxl import Workbook

from fba_label_tool.mapping import MappingError, load_mapping


def test_load_csv_trims_headers_and_values(tmp_path: Path) -> None:
    path = tmp_path / "mapping.csv"
    path.write_text(
        " ASIN , FNSKU , SKU , MID , LEFT , RIGHT \n"
        " B0HFTEST01 , X00590Q623 , SKU + , Mid , New , Made In China \n",
        encoding="utf-8",
    )
    record = load_mapping(path)["X00590Q623"]
    assert record.asin == "B0HFTEST01"
    assert record.sku == "SKU +"
    assert record.right == "Made In China"


def test_load_xlsx_keeps_fnsku_as_text(tmp_path: Path) -> None:
    path = tmp_path / "mapping.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["ASIN", "FNSKU", "SKU", "MID", "LEFT", "RIGHT"])
    sheet.append(["B0HFTEST01", "0012345678", "SKU", "", "", ""])
    workbook.save(path)
    assert "0012345678" in load_mapping(path)


def test_duplicate_fnsku_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "mapping.csv"
    path.write_text(
        "ASIN,FNSKU,SKU,MID,LEFT,RIGHT\n"
        "B0HFTEST01,X00590Q623,A,,,\n"
        "B0HFTEST02,X00590Q623,B,,,\n",
        encoding="utf-8",
    )
    with pytest.raises(MappingError) as error:
        load_mapping(path)
    assert error.value.code == "DUPLICATE_FNSKU_MAPPING"


def test_legacy_mapping_treats_asin_column_as_fnsku(tmp_path: Path) -> None:
    path = tmp_path / "legacy.csv"
    path.write_text("ASIN,SKU_NAME,MID,LEFT,RIGHT\nX00590Q623,OLD SKU,,,\n", encoding="utf-8")
    record = load_mapping(path)["X00590Q623"]
    assert record.asin == ""
    assert record.fnsku == "X00590Q623"
    assert record.sku == "OLD SKU"
