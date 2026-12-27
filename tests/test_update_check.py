import io
import json

import pytest

from adif_hub import __version__
from adif_hub.core import update_check


def test_version_is_read_from_checkout():
    assert __version__ != "0.0.0"


@pytest.mark.parametrize("tag,current,newer", [
    ("v0.6.0", "0.5.2", True), ("v0.10.0", "0.9.9", True),
    ("v0.5.2", "0.5.2", False), ("v0.5.1", "0.5.2", False),
    ("nightly", "0.5.2", False), ("v1.0.0", "0.0.0", False),
])
def test_is_newer(tag, current, newer):
    assert update_check.is_newer(tag, current) is newer


def test_fetch_newer_version(monkeypatch):
    monkeypatch.setattr(
        update_check.urllib.request, "urlopen",
        lambda req, timeout: io.BytesIO(json.dumps({"tag_name": "v9.0.0"}).encode()))
    assert update_check.fetch_newer_version("0.5.2") == "9.0.0"
    assert update_check.fetch_newer_version("9.0.0") is None
