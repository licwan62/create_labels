from __future__ import annotations

import re


INVALID_WINDOWS_CHARS = re.compile(r'[<>:"/\\|?*]')
WINDOWS_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{number}" for number in range(1, 10)),
    *(f"LPT{number}" for number in range(1, 10)),
}


def sanitize_filename(value: str) -> str:
    clean = INVALID_WINDOWS_CHARS.sub("_", value).rstrip(" .")
    if not clean:
        return "_"
    if clean.upper() in WINDOWS_RESERVED_NAMES:
        return f"_{clean}"
    return clean

