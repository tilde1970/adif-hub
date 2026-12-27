"""ADIF Hub - Central aggregator for amateur radio logging sources."""

from importlib.metadata import PackageNotFoundError, version as _version

try:
    __version__ = _version("adif-hub")
except PackageNotFoundError:
    __version__ = "0.0.0"

__author__ = "ADIF Hub"