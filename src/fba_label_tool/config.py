from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml


DEFAULT_CONFIG: dict[str, Any] = {
    "extract": {
        "fnsku_regex": r"^[A-Z0-9]{10}$",
        "barcode_fallback_crop_mm": None,
    },
    "output": {
        "page_size_mode": "fixed",
        "width_mm": 70.0,
        "height_mm": 25.0,
        "padding_mm": 5.0,
        "duplicate_filename_strategy": "append_fnsku",
    },
    "layout": {
        "barcode": {
            "x0_mm": 0.5,
            "y0_mm": 0.65,
            "x1_mm": 70.0,
            "y1_mm": 8.7,
            "keep_horizontal_ratio": True,
            "allow_vertical_scale": True,
        },
        "fnsku": {"x_mm": 35.35, "baseline_y_mm": 13.04, "anchor": "center", "font": "helv", "font_size_pt": 10.0},
        "mid": {"x_mm": 35.0, "baseline_y_mm": 16.20, "anchor": "center", "font": "helv", "font_size_pt": 5.5},
        "left": {"x_mm": 5.92, "baseline_y_mm": 20.55, "anchor": "left", "font": "helv", "font_size_pt": 9.0},
        "right": {"x_mm": 63.80, "baseline_y_mm": 20.55, "anchor": "right", "font": "helv", "font_size_pt": 9.0},
    },
    "fonts": {"default": {"name": "helv", "file": None}},
    "reports": {"manifest": True, "errors": True},
}


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class AppConfig:
    data: dict[str, Any]
    source_path: Path

    def section(self, name: str) -> dict[str, Any]:
        return self.data[name]


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _deep_merge(base[key], value)
        else:
            base[key] = value
    return base


def _positive_number(value: Any, field: str) -> None:
    if not isinstance(value, (int, float)) or isinstance(value, bool) or value <= 0:
        raise ConfigError(f"{field} must be a positive number")


def _validate(data: dict[str, Any]) -> None:
    output = data["output"]
    if output["page_size_mode"] not in {"fixed", "source"}:
        raise ConfigError("output.page_size_mode must be 'fixed' or 'source'")
    _positive_number(output["width_mm"], "output.width_mm")
    _positive_number(output["height_mm"], "output.height_mm")
    if not isinstance(output["padding_mm"], (int, float)) or isinstance(output["padding_mm"], bool) or output["padding_mm"] < 0:
        raise ConfigError("output.padding_mm must be a non-negative number")
    if output["duplicate_filename_strategy"] not in {"append_fnsku", "error"}:
        raise ConfigError("output.duplicate_filename_strategy must be 'append_fnsku' or 'error'")

    barcode = data["layout"]["barcode"]
    for field in ("x0_mm", "y0_mm", "x1_mm", "y1_mm"):
        if not isinstance(barcode[field], (int, float)):
            raise ConfigError(f"layout.barcode.{field} must be numeric")
    if barcode["x1_mm"] <= barcode["x0_mm"] or barcode["y1_mm"] <= barcode["y0_mm"]:
        raise ConfigError("layout.barcode must have positive width and height")

    for name in ("fnsku", "mid", "left", "right"):
        item = data["layout"][name]
        if item["anchor"] not in {"left", "center", "right"}:
            raise ConfigError(f"layout.{name}.anchor must be left, center, or right")
        _positive_number(item["font_size_pt"], f"layout.{name}.font_size_pt")

    fallback = data["extract"].get("barcode_fallback_crop_mm")
    if fallback is not None and (not isinstance(fallback, list) or len(fallback) != 4):
        raise ConfigError("extract.barcode_fallback_crop_mm must be null or [x0, y0, x1, y1]")


def load_config(path: str | Path) -> AppConfig:
    source_path = Path(path).resolve()
    try:
        raw = yaml.safe_load(source_path.read_text(encoding="utf-8")) or {}
    except OSError as exc:
        raise ConfigError(f"Cannot read config: {source_path}: {exc}") from exc
    except yaml.YAMLError as exc:
        raise ConfigError(f"Invalid YAML in {source_path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise ConfigError("Config root must be a mapping")
    # Backward compatibility for the first release, which called the printed
    # FNSKU an ASIN in configuration keys.
    extract = raw.get("extract")
    if isinstance(extract, dict) and "asin_regex" in extract and "fnsku_regex" not in extract:
        extract["fnsku_regex"] = extract.pop("asin_regex")
    layout = raw.get("layout")
    if isinstance(layout, dict) and "asin" in layout and "fnsku" not in layout:
        layout["fnsku"] = layout.pop("asin")
    output = raw.get("output")
    if isinstance(output, dict) and output.get("duplicate_filename_strategy") == "append_asin":
        output["duplicate_filename_strategy"] = "append_fnsku"
    data = _deep_merge(deepcopy(DEFAULT_CONFIG), raw)
    font_file = data["fonts"]["default"].get("file")
    if font_file:
        font_path = Path(font_file)
        if not font_path.is_absolute():
            font_path = source_path.parent / font_path
        data["fonts"]["default"]["file"] = str(font_path.resolve())
    _validate(data)
    return AppConfig(data=data, source_path=source_path)
