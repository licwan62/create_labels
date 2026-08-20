from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pymupdf


ROOT = Path(__file__).parents[1]
SCRIPT = ROOT / "release/fba-label-gui/fba_label_gui.py"


def load_standalone_module():
    spec = importlib.util.spec_from_file_location("fba_label_gui_standalone", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_standalone_defaults_match_current_config() -> None:
    module = load_standalone_module()
    assert module.DEFAULT_SETTINGS["output"]["width_mm"] == 70
    assert module.DEFAULT_SETTINGS["output"]["height_mm"] == 25
    assert module.DEFAULT_SETTINGS["output"]["padding_mm"] == 1
    assert module.DEFAULT_SETTINGS["layout"]["fnsku"]["font_size_pt"] == 10
    module.validate_settings(module.DEFAULT_SETTINGS)


def test_standalone_builds_label_without_repo_package(tmp_path: Path) -> None:
    module = load_standalone_module()
    result = module.run_build(
        ROOT / "doc/input/production.pdf",
        ROOT / "mapping.csv",
        tmp_path,
        module.DEFAULT_SETTINGS,
        limit=1,
    )
    assert result == {
        "pages": 1,
        "success": 1,
        "failed": 0,
        "missing_mapping": 0,
        "barcode_error": 0,
    }
    labels = list((tmp_path / "labels").glob("*.pdf"))
    assert len(labels) == 1
    with pymupdf.open(labels[0]) as document:
        page = document[0]
        assert abs(page.rect.width * 25.4 / 72 - 72) < 0.1
        assert abs(page.rect.height * 25.4 / 72 - 27) < 0.1
        assert "X00590Q623" in page.get_text()
        assert page.get_drawings()

