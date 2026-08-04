"""Tests for adif_hub.core.secrets — keyring-backed secret storage."""

from __future__ import annotations

import pytest

keyring = pytest.importorskip("keyring")
from keyring.backend import KeyringBackend
from keyring.errors import PasswordDeleteError

from adif_hub.core import secrets as s


class _InMemoryBackend(KeyringBackend):
    """Minimal keyring backend that stores secrets in a dict."""

    priority = 10

    def __init__(self) -> None:
        self.store: dict[tuple[str, str], str] = {}

    def set_password(self, service: str, username: str, password: str) -> None:
        self.store[(service, username)] = password

    def get_password(self, service: str, username: str) -> str | None:
        return self.store.get((service, username))

    def delete_password(self, service: str, username: str) -> None:
        if (service, username) not in self.store:
            raise PasswordDeleteError("no such entry")
        del self.store[(service, username)]


@pytest.fixture
def backend(monkeypatch):
    """Swap the keyring backend for an in-memory one for the test."""
    original = keyring.get_keyring()
    be = _InMemoryBackend()
    keyring.set_keyring(be)
    yield be
    keyring.set_keyring(original)


class TestBasicOps:
    def test_set_get_delete_round_trip(self, backend):
        assert s.set("sources.lotw.password", "geheim") is True
        assert s.get("sources.lotw.password") == "geheim"
        s.delete("sources.lotw.password")
        assert s.get("sources.lotw.password") is None

    def test_set_empty_string_deletes_entry(self, backend):
        s.set("sources.lotw.password", "foo")
        assert s.get("sources.lotw.password") == "foo"
        s.set("sources.lotw.password", "")
        assert s.get("sources.lotw.password") is None

    def test_delete_missing_entry_is_noop(self, backend):
        s.delete("does.not.exist")   # must not raise


class TestStripAndPersist:
    def test_moves_all_secret_fields_and_blanks_cfg(self, backend):
        cfg = {
            "sources": {
                "lotw":     {"username": "DL1ABC", "password": "lotw_pw"},
                "eqsl":     {"password": "eqsl_pw"},
                "wavelog":  {"api_key": "WL_KEY", "base_url": "https://x"},
            },
            "outputs": {
                "hrdlog_upload": {"upload_code": "HRD_CODE",
                                  "callsign": "DL1ABC"},
            },
        }
        scrubbed, moved = s.strip_and_persist(cfg)

        assert moved == 4
        # Original dict untouched
        assert cfg["sources"]["lotw"]["password"] == "lotw_pw"
        # Scrubbed copy has all secrets blanked
        assert scrubbed["sources"]["lotw"]["password"] == ""
        assert scrubbed["sources"]["eqsl"]["password"] == ""
        assert scrubbed["sources"]["wavelog"]["api_key"] == ""
        assert scrubbed["outputs"]["hrdlog_upload"]["upload_code"] == ""
        # Non-secret fields preserved
        assert scrubbed["sources"]["lotw"]["username"] == "DL1ABC"
        assert scrubbed["sources"]["wavelog"]["base_url"] == "https://x"
        assert scrubbed["outputs"]["hrdlog_upload"]["callsign"] == "DL1ABC"
        # Keyring has the values
        assert s.get("sources.lotw.password") == "lotw_pw"
        assert s.get("sources.wavelog.api_key") == "WL_KEY"
        assert s.get("outputs.hrdlog_upload.upload_code") == "HRD_CODE"

    def test_empty_secret_values_do_not_inflate_moved_count(self, backend):
        cfg = {"sources": {"lotw": {"password": ""}}}
        _, moved = s.strip_and_persist(cfg)
        assert moved == 0

    def test_missing_paths_are_skipped(self, backend):
        # Only a subset of SECRET_FIELDS present — rest should not crash
        cfg = {"sources": {"lotw": {"password": "x"}}}
        scrubbed, moved = s.strip_and_persist(cfg)
        assert moved == 1
        assert scrubbed["sources"]["lotw"]["password"] == ""


class TestResolve:
    def test_fills_cfg_from_keyring(self, backend):
        s.set("sources.lotw.password", "from_keyring")
        s.set("outputs.wavelog.api_key", "WL_from_keyring")
        cfg = {
            "sources": {"lotw": {"password": ""}},
            "outputs": {"wavelog": {"api_key": ""}},
        }
        resolved = s.resolve(cfg)
        assert resolved["sources"]["lotw"]["password"] == "from_keyring"
        assert resolved["outputs"]["wavelog"]["api_key"] == "WL_from_keyring"
        # Original cfg untouched (deep copy semantics)
        assert cfg["sources"]["lotw"]["password"] == ""

    def test_keyring_wins_over_plaintext(self, backend):
        """If both keyring and YAML have a value, keyring is authoritative."""
        s.set("sources.lotw.password", "keyring_value")
        cfg = {"sources": {"lotw": {"password": "leftover_plaintext"}}}
        resolved = s.resolve(cfg)
        assert resolved["sources"]["lotw"]["password"] == "keyring_value"

    def test_roundtrip_strip_then_resolve(self, backend):
        cfg = {
            "sources": {"eqsl": {"password": "eqsl_pw"}},
            "outputs": {"clublog_upload": {"api_key": "CL", "password": "CL_pw"}},
        }
        scrubbed, _ = s.strip_and_persist(cfg)
        # scrubbed is what hits disk; resolve() is what the app sees at startup
        restored = s.resolve(scrubbed)
        assert restored["sources"]["eqsl"]["password"] == "eqsl_pw"
        assert restored["outputs"]["clublog_upload"]["api_key"] == "CL"
        assert restored["outputs"]["clublog_upload"]["password"] == "CL_pw"