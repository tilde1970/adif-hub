"""Secret storage via the OS keyring (libsecret/KWallet/Keychain/WinCred).

Every password, API key or upload code listed in :data:`SECRET_FIELDS` is
kept out of ``config.yaml`` and stored in the user's OS keyring instead.

Usage
-----
- At startup, call :func:`resolve` with the raw config loaded from YAML.
  The returned dict is the runtime view with secrets filled in from the
  keyring.  The raw YAML on disk stays secret-free.
- When writing config back to disk, call :func:`strip_and_persist` on a
  copy of the dict *before* ``yaml.dump``.  Non-empty secret values are
  moved to the keyring and blanked out in the returned dict.

Graceful degradation
--------------------
If the ``keyring`` package is missing or the backend cannot be reached
(e.g. headless box with no DBus/KWallet/libsecret), all helpers fall back
to no-ops: :func:`is_available` returns ``False``, :func:`get` returns
``None``, :func:`set` returns ``False``.  Callers then simply leave the
secret in the config dict, preserving the pre-keyring plaintext flow.
"""

from __future__ import annotations

import copy
import logging
import threading
from typing import Any

log = logging.getLogger(__name__)

_backend_lock = threading.Lock()
_backend_cache: Any = "_unset"  # sentinel; distinguishes "not probed" from "unavailable" (None)

# Service name used for every keyring entry, so all ADIF Hub secrets group
# together in GNOME Keyring / KWallet / macOS Keychain UIs.
SERVICE = "adif_hub"

# Dotted paths into the config dict that contain secrets.
# Listed explicitly so we never accidentally migrate a non-secret field
# (e.g. ``callsign`` or ``username``) and never miss a new one on grep.
SECRET_FIELDS: tuple[str, ...] = (
    # Sources
    "sources.cqrlog.password",
    "sources.lotw.password",
    "sources.eqsl.password",
    "sources.qrz_logbook.api_key",
    "sources.qrz_logbook.password",
    "sources.wavelog.api_key",
    # Outputs
    "outputs.lotw_upload.passphrase",
    "outputs.wavelog.api_key",
    "outputs.wavelog.v2_token",
    "outputs.qrz_upload.api_key",
    "outputs.hamqth_upload.password",
    "outputs.hrdlog_upload.upload_code",
)


# --------------------------------------------------------------------------
# Backend availability
# --------------------------------------------------------------------------

def _backend():
    """Return the keyring module, or None if unusable on this system.

    The backend probe (import + a D-Bus round trip via
    ``keyring.get_keyring()``) is cached process-wide after the first call
    — availability doesn't change during a run, and re-probing on every
    get/set/delete added needless latency, especially now that
    :func:`resolve` calls this concurrently from a thread pool.
    """
    global _backend_cache
    if _backend_cache != "_unset":
        return _backend_cache
    with _backend_lock:
        if _backend_cache != "_unset":
            return _backend_cache
        try:
            import keyring
            import keyring.errors  # noqa: F401  — presence check
        except ImportError:
            _backend_cache = None
            return None
        try:
            # Probe the backend: this raises on missing DBus, locked wallet, etc.
            keyring.get_keyring()
        except Exception as exc:
            log.warning("Keyring backend unavailable: %s", exc)
            _backend_cache = None
            return None
        _backend_cache = keyring
        return keyring


def is_available() -> bool:
    """True if the OS keyring can be used for secret storage."""
    return _backend() is not None


# --------------------------------------------------------------------------
# Low-level get/set/delete
# --------------------------------------------------------------------------

def get(path: str) -> str | None:
    """Fetch a secret by its dotted config path.

    Returns None if the keyring is unavailable or the entry doesn't exist.
    """
    kr = _backend()
    if kr is None:
        return None
    try:
        return kr.get_password(SERVICE, path)
    except Exception as exc:
        log.warning("Keyring read failed for %s: %s", path, exc)
        return None


def set(path: str, value: str) -> bool:
    """Store a secret.  Returns True on success.

    Empty values trigger :func:`delete` so the keyring doesn't accumulate
    stale zero-length entries.
    """
    kr = _backend()
    if kr is None:
        return False
    if not value:
        delete(path)
        return True
    try:
        kr.set_password(SERVICE, path, value)
        return True
    except Exception as exc:
        log.warning("Keyring write failed for %s: %s", path, exc)
        return False


def delete(path: str) -> None:
    """Remove a secret if present.  No-op otherwise."""
    kr = _backend()
    if kr is None:
        return
    try:
        kr.delete_password(SERVICE, path)
    except Exception:
        # PasswordDeleteError when the entry doesn't exist — expected
        pass


# --------------------------------------------------------------------------
# Dict traversal helpers
# --------------------------------------------------------------------------

def _get_path(cfg: dict, path: str) -> Any:
    node: Any = cfg
    for key in path.split("."):
        if not isinstance(node, dict):
            return None
        node = node.get(key)
        if node is None:
            return None
    return node


def _set_path(cfg: dict, path: str, value: Any) -> None:
    parts = path.split(".")
    node = cfg
    for key in parts[:-1]:
        nxt = node.get(key)
        if not isinstance(nxt, dict):
            nxt = {}
            node[key] = nxt
        node = nxt
    node[parts[-1]] = value


# --------------------------------------------------------------------------
# Resolve / strip-and-persist
# --------------------------------------------------------------------------

def resolve(cfg: dict) -> dict:
    """Return a deep copy of *cfg* with secrets filled in from the keyring.

    Keyring values take precedence over any plaintext value still sitting
    in *cfg* — that way, if the user edited the YAML by hand, the keyring
    remains authoritative (and :func:`strip_and_persist` will clean the
    YAML on the next save).

    When the keyring is unavailable the cfg is returned unchanged.

    Each keyring read is a blocking D-Bus round trip; fetching all
    SECRET_FIELDS in a thread pool instead of sequentially cuts app-startup
    latency roughly by the parallelism factor instead of the field count.
    """
    if not is_available():
        return cfg
    out = copy.deepcopy(cfg)
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=min(8, len(SECRET_FIELDS))) as pool:
        kr_vals = dict(zip(SECRET_FIELDS, pool.map(get, SECRET_FIELDS)))
    for path in SECRET_FIELDS:
        kr_val = kr_vals[path]
        if kr_val is None:
            continue
        # Only overwrite if the existing field is a string (exists and is
        # typed as secret) — skip silently for configs that predate the
        # field (e.g. removed sources).
        existing = _get_path(out, path)
        if existing is None and kr_val == "":
            continue
        _set_path(out, path, kr_val)
    return out


def forget_cleared(old: dict, new: dict) -> None:
    """Remove secrets the user has emptied, or they come back at the next start.

    Only where *old* held a value: a failed keyring read leaves it empty and
    must not delete anything.
    """
    for path in SECRET_FIELDS:
        if _get_path(old, path) and _get_path(new, path) == "":
            delete(path)


def strip_and_persist(cfg: dict) -> tuple[dict, int]:
    """Move secrets from *cfg* into the keyring.

    Returns ``(scrubbed_cfg, moved_count)``:

    - ``scrubbed_cfg`` is a deep copy with every SECRET_FIELDS value
      replaced by ``""`` (so the YAML on disk is secret-free).
    - ``moved_count`` is how many non-empty values were written to the
      keyring.

    When the keyring is unavailable the cfg is returned unchanged and
    ``moved_count`` is 0 — callers fall back to the plaintext YAML path.
    """
    if not is_available():
        return cfg, 0
    out = copy.deepcopy(cfg)
    moved = 0
    for path in SECRET_FIELDS:
        value = _get_path(out, path)
        if not isinstance(value, str):
            continue
        if value:
            if not set(path, value):
                continue      # e.g. locked keyring: better in the file than lost
            moved += 1
        _set_path(out, path, "")
    return out, moved