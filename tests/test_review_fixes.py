"""Faults found by the reviews of v0.9.28."""

from datetime import date, time

import pytest

from adif_hub.core.hub import _normalize_mode
from adif_hub.core.qso import QSO
from adif_hub.core.merge_rules import _base_call, status_upgrades
from adif_hub.sync.peer import _Replay

from tests.test_wavelog_status import _qso, hub  # noqa: F401


@pytest.mark.parametrize("call,base", [
    ("EA8/G4X", "G4X"), ("SV9/G3A", "G3A"), ("SV9/K1X/P", "K1X"),
    ("OE/SQ5TDW/P", "SQ5TDW"), ("VP2E/K1A", "K1A"), ("DL1ABC/QRP", "DL1ABC"), ("DL1ABC", "DL1ABC"),
])
def test_base_call(call, base):
    assert _base_call(call) == base


def test_confirmation_finds_the_call_without_suffix(hub):  # noqa: F811
    hub.store.insert_or_merge(_qso("DL1ABC", _source="QLog"))
    online = _qso("DL1ABC/P", _source="eQSL")
    assert hub.store.find_existing(online).call == "DL1ABC"
    assert hub.store.find_existing(_qso("DL1AB", _source="eQSL")) is None


def test_status_reaches_a_vara_qso_read_back_from_the_queue(hub):  # noqa: F811
    hub.store.insert_or_merge(_qso("DL2XY", mode="VARA HF", submode=""))
    queued = _qso("DL2XY", mode="DYNAMIC", submode="VARA HF")
    hub._apply_status(queued, {"eqsl_qsl_sent": "Y"})
    assert hub.store.get_all()[0].eqsl_qsl_sent == "Y"
    assert queued.mode == "DYNAMIC"          # the queue's copy is untouched


def test_pipe_in_an_unknown_field_survives(hub):  # noqa: F811
    hub.store.insert_or_merge(_qso("DL3P", extra={"app_x": "a|b", "c": "d"}))
    assert hub.store.get_all()[0].extra == {"app_x": "a|b", "c": "d"}


def test_status_upgrades_respect_ignore_and_verified():
    have = QSO(call="A", eqsl_qsl_rcvd="I", lotw_qsl_rcvd="Y")
    news = QSO(call="A", eqsl_qsl_rcvd="Y", lotw_qsl_rcvd="V",
               dcl_qsl_rcvd="Y")
    assert status_upgrades(have, news) == {"lotw_qsl_rcvd": "V",
                                           "dcl_qsl_rcvd": "Y"}


def test_peer_request_is_accepted_once_and_only_fresh():
    import time as clock
    replay = _Replay()
    request = {"ts": clock.time(), "nonce": "a"}
    assert replay.accept(request)
    assert not replay.accept(request)
    assert not replay.accept({"ts": clock.time() - 3600, "nonce": "b"})
    assert not replay.accept({"qsos": ""})


def test_pipe_survives_a_merge_and_ignore_stays(hub):  # noqa: F811
    hub.store.insert_or_merge(_qso("DL4P", lotw_qsl_rcvd="I"))
    hub.store.insert_or_merge(_qso("DL4P", _source="QLog", lotw_qsl_rcvd="Y",
                                   extra={"app_x": "GP | 100W=max"}))
    stored = hub.store.get_all()[0]
    assert stored.extra == {"app_x": "GP | 100W=max"}
    assert stored.lotw_qsl_rcvd == "I"


def test_sync_request_is_remembered_across_restarts(tmp_path):
    import time as clock
    request = {"ts": clock.time(), "nonce": "n"}
    assert _Replay(tmp_path / "seen.json").accept(request)
    assert not _Replay(tmp_path / "seen.json").accept(request)


def test_secret_stays_in_the_file_if_the_keyring_refuses(monkeypatch):
    from adif_hub.core import secrets
    monkeypatch.setattr(secrets, "is_available", lambda: True)
    monkeypatch.setattr(secrets, "set", lambda path, value: False)
    cfg = {"sources": {"eqsl": {"password": "pw"}}}
    assert secrets.strip_and_persist(cfg)[0] == cfg
