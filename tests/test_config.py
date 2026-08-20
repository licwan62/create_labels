from pathlib import Path

from fba_label_tool.config import load_config


def test_legacy_asin_config_keys_are_migrated(tmp_path: Path) -> None:
    path = tmp_path / "legacy.yaml"
    path.write_text(
        "extract:\n"
        "  asin_regex: '^[A-Z0-9]{10}$'\n"
        "output:\n"
        "  duplicate_filename_strategy: append_asin\n"
        "layout:\n"
        "  asin:\n"
        "    x_mm: 30\n"
        "    baseline_y_mm: 12\n"
        "    anchor: center\n"
        "    font: helv\n"
        "    font_size_pt: 9\n",
        encoding="utf-8",
    )
    config = load_config(path)
    assert config.section("extract")["fnsku_regex"] == "^[A-Z0-9]{10}$"
    assert config.section("layout")["fnsku"]["x_mm"] == 30
    assert config.section("output")["duplicate_filename_strategy"] == "append_fnsku"

