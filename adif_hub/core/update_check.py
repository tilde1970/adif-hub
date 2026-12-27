"""Ask GitHub whether a newer ADIF Hub release exists.

Only reads the public "latest release" endpoint; nothing about the user or
the log is sent.  Installing is left to the user (or Gear Lever).
"""

from __future__ import annotations

import json
import re
import urllib.request

from .. import __version__

_API_URL = "https://api.github.com/repos/tilde1970/adif-hub/releases/latest"
RELEASES_URL = "https://github.com/tilde1970/adif-hub/releases/latest"


def _parse(version: str) -> tuple[int, ...] | None:
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", version.strip())
    return tuple(int(x) for x in m.groups()) if m else None


def is_newer(candidate: str, current: str) -> bool:
    new, old = _parse(candidate), _parse(current)
    if new is None or old is None or old == (0, 0, 0):
        return False   # unknown version — don't nag
    return new > old


def fetch_newer_version(current: str = __version__,
                        timeout: float = 10.0) -> str | None:
    """Return the newer release's version ("0.6.0"), or None if up to date.

    Raises OSError / ValueError if GitHub cannot be reached or understood.
    """
    req = urllib.request.Request(_API_URL, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": "ADIF-Hub",
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        tag = str(json.load(resp).get("tag_name", ""))
    return tag.lstrip("v") if is_newer(tag, current) else None
