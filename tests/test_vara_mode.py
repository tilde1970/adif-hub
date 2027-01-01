"""VARA is a submode of DYNAMIC; both spellings are one contact."""

from datetime import date, time

import pytest

from adif_hub.core.adif_modes import tracking_mode
from adif_hub.core.hub import _normalize_mode
from adif_hub.core.qso import QSO, upload_key
from adif_hub.core.store import QsoStore


def _qso(mode, submode="", source="QLog", seconds=0):
    return QSO(call="CT2HJB", band="40m", mode=mode, submode=submode,
               qso_date=date(2023, 2, 5), time_on=time(8, 45, seconds),
               _source=source)


def test_dynamic_is_normalised_and_exported_again():
    qso = _qso("DYNAMIC", "VARA HF")
    before = upload_key(qso)
    _normalize_mode(qso)
    assert (qso.mode, qso.submode) == ("VARA HF", "")
    fields = qso.adif_fields
    assert (fields["mode"], fields["submode"]) == ("DYNAMIC", "VARA HF")
    assert upload_key(qso) == before
    assert tracking_mode(qso.mode) == "DYNAMIC"


def test_stored_twins_are_merged_once(tmp_path):
    path = tmp_path / "q.db"
    store = QsoStore(path)
    # as an older version stored them
    store.insert_or_merge(_qso("VARA HF", source="QRZ.com"))
    store.insert_or_merge(_qso("DYNAMIC", "VARA HF", seconds=27))
    assert len(store.get_all()) == 2
    store._conn.execute("PRAGMA user_version = 3")
    store._conn.commit()
    store.close()

    rows = QsoStore(path).get_all()
    assert [(q.mode, q.submode, q.time_on.second) for q in rows] == [("VARA HF", "", 27)]
    assert set(rows[0]._source.split("+")) == {"QLog", "QRZ.com"}


@pytest.mark.parametrize("given,stored,exported", [
    (("FT2", ""), ("FT2", ""), ("MFSK", "FT2")),
    (("MFSK", "FT2"), ("FT2", ""), ("MFSK", "FT2")),
    (("MFSK", "JTTY"), ("JTTY", ""), ("MFSK", "JTTY")),
    (("DYNAMIC", "FREEDATA"), ("FREEDATA", ""), ("DYNAMIC", "FREEDATA")),
    (("PSK31", ""), ("PSK", "PSK31"), ("PSK", "PSK31")),
    (("DATA", "PSK31"), ("PSK", "PSK31"), ("PSK", "PSK31")),
    (("C4FM", ""), ("DIGITALVOICE", "C4FM"), ("DIGITALVOICE", "C4FM")),
    (("USB", ""), ("SSB", "USB"), ("SSB", "USB")),
    (("FSQCALL", ""), ("FSQ", ""), ("MFSK", "FSQCALL")),
    (("FT8", ""), ("FT8", ""), ("FT8", "")),
])
def test_one_spelling_per_mode(given, stored, exported):
    qso = _qso(*given)
    _normalize_mode(qso)
    assert (qso.mode, qso.submode) == stored
    fields = qso.adif_fields
    assert (fields["mode"], fields.get("submode", "")) == exported
    # the upload key survives the ADIF round trip
    again = _qso(*exported)
    assert upload_key(again) == upload_key(qso)
    _normalize_mode(again)
    assert (again.mode, again.submode) == stored
