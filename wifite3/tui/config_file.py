#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Persist TUI preferences to ``~/.config/wifite3/config.toml``.

Reads with the stdlib ``tomllib`` when present (Python 3.11+) and falls back
to a tiny flat-key parser on 3.10. Only a handful of scalar settings are
stored, so a flat ``key = value`` file is all we need, and it stays valid TOML.
"""

from __future__ import annotations

import os
from pathlib import Path

CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config"))) / "wifite3"
CONFIG_PATH = CONFIG_DIR / "config.toml"


def _mini_parse(text: str) -> dict:
    """Parse the flat ``key = value`` subset we write (TOML-compatible)."""
    out: dict = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if not key:
            continue
        if value and value[0] in "\"'" and value[-1:] == value[0]:
            out[key] = value[1:-1]
        elif value in ("true", "false"):
            out[key] = value == "true"
        else:
            try:
                out[key] = int(value)
            except ValueError:
                out[key] = value
    return out


def load() -> dict:
    """Return the saved settings, or an empty dict if there is no usable file."""
    try:
        text = CONFIG_PATH.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return {}
    try:
        import tomllib

        return tomllib.loads(text)
    except ModuleNotFoundError:
        return _mini_parse(text)
    except Exception:
        return {}


def _fmt(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    escaped = str(value).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def save(values: dict) -> bool:
    """Write the given scalar settings. Returns True on success."""
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        lines = ["# wifite3 TUI preferences — edit or delete freely"]
        lines += [f"{key} = {_fmt(val)}" for key, val in values.items()]
        CONFIG_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return True
    except OSError:
        return False


if __name__ == "__main__":  # tiny self-check
    import tempfile

    tmp = Path(tempfile.mkdtemp())
    globals()["CONFIG_DIR"] = tmp
    globals()["CONFIG_PATH"] = tmp / "config.toml"
    sample = {"band": "all", "scan_time": 60, "min_power": 0, "wordlist": 'a "b".txt', "pmkid": True, "wps": False}
    assert save(sample)
    got = load()
    assert got == sample, got
    print("config_file self-check OK:", got)
