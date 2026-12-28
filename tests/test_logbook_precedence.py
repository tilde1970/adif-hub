"""Online services must not replace contact data from the logbook."""

import pytest

from adif_hub.core.hub import _normalize_mode
from adif_hub.core.store import QsoStore

from tests.test_wavelog_status import _qso


def _merged(tmp_path, *records):
    store = QsoStore(tmp_path / "q.db")
    for source, fields in records:
        store.insert_or_merge(_qso("HA7UL", _source=source, **fields))
    return store.get_all()[0]


def test_online_service_keeps_logbook_name(tmp_path):
    q = _merged(tmp_path,
                ("WSJT-X ADIF", {}),
                ("QLog", {"name": "Ferenc Horváth"}),
                ("QRZ.com", {"name": "Ferenc Horv??", "qth": "Érd"}))
    assert (q.name, q.qth) == ("Ferenc Horváth", "Érd")   # empty is still filled


def test_online_service_still_beats_radio_log(tmp_path):
    q = _merged(tmp_path,
                ("WSJT-X ADIF", {"name": "OM"}),
                ("QRZ.com", {"name": "Ferenc"}))
    assert q.name == "Ferenc"


@pytest.mark.parametrize("sideband", ["LSB", "usb"])
def test_sideband_as_mode_is_ssb(sideband):
    qso = _qso("5P4MG")
    qso.mode = sideband
    _normalize_mode(qso)
    assert (qso.mode, qso.submode) == ("SSB", sideband.upper())
