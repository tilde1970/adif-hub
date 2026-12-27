"""ADIF Hub - Central aggregator for amateur radio logging sources."""

import re as _re
from importlib.metadata import PackageNotFoundError, version as _version
from pathlib import Path as _Path


def _read_version() -> str:
    # In a source checkout the install metadata may be outdated.
    try:
        text = (_Path(__file__).parent.parent / "pyproject.toml").read_text(
            encoding="utf-8")
        match = _re.search(r'^name = "adif-hub"\nversion = "([^"]+)"', text, _re.M)
        if match:
            return match.group(1)
    except OSError:
        pass
    try:
        return _version("adif-hub")
    except PackageNotFoundError:
        return "0.0.0"


__version__ = _read_version()

__author__ = "ADIF Hub"