"""Tests for the QsoStore deduplication and merging logic."""

import tempfile
from datetime import date, time
from pathlib import Path

import pytest

from adif_hub.core.store import QsoStore
from adif_hub.core.qso import QSO


@pytest.fixture
def store(tmp_path):
    return QsoStore(tmp_path / "test.db", time_window_s=120)


def _qso(**kwargs) -> QSO:
    defaults = dict(
        call="DL1ABC", band="20m", mode="FT8",
        qso_date=date(2024, 6, 1), time_on=time(12, 0, 0),
    )
    defaults.update(kwargs)
    return QSO(**defaults)


class TestInsert:
    def test_new_qso_is_inserted(self, store):
        qso = _qso()
        _, action = store.insert_or_merge(qso)
        assert action == "inserted"
        assert store.count() == 1

    def test_two_different_calls(self, store):
        store.insert_or_merge(_qso(call="DL1ABC"))
        store.insert_or_merge(_qso(call="G3XYZ"))
        assert store.count() == 2

    def test_different_band_not_duplicate(self, store):
        store.insert_or_merge(_qso(band="20m"))
        store.insert_or_merge(_qso(band="40m"))
        assert store.count() == 2

    def test_different_mode_not_duplicate(self, store):
        store.insert_or_merge(_qso(mode="FT8"))
        store.insert_or_merge(_qso(mode="CW"))
        assert store.count() == 2


class TestDedup:
    def test_exact_duplicate_not_inserted(self, store):
        store.insert_or_merge(_qso())
        _, action = store.insert_or_merge(_qso())
        assert action == "duplicate"
        assert store.count() == 1

    def test_within_window_is_duplicate(self, store):
        store.insert_or_merge(_qso(time_on=time(12, 0, 0)))
        _, action = store.insert_or_merge(_qso(time_on=time(12, 1, 30)))  # 90s later
        assert action in ("duplicate", "merged")
        assert store.count() == 1

    def test_outside_window_is_new(self, store):
        store.insert_or_merge(_qso(time_on=time(12, 0, 0)))
        _, action = store.insert_or_merge(_qso(time_on=time(12, 3, 0)))  # 180s later
        assert action == "inserted"
        assert store.count() == 2

    def test_call_case_insensitive(self, store):
        store.insert_or_merge(_qso(call="dl1abc"))
        _, action = store.insert_or_merge(_qso(call="DL1ABC"))
        assert action in ("duplicate", "merged")
        assert store.count() == 1


class TestMerge:
    def test_empty_field_filled_from_duplicate(self, store):
        store.insert_or_merge(_qso(name=""))
        _, action = store.insert_or_merge(_qso(name="Hans"))
        assert action == "merged"
        qsos = store.get_all()
        assert qsos[0].name == "Hans"

    def test_existing_field_not_overwritten(self, store):
        store.insert_or_merge(_qso(name="Hans"))
        _, action = store.insert_or_merge(_qso(name="Peter"))
        # "Hans" was set first — should not be overwritten
        qsos = store.get_all()
        assert qsos[0].name == "Hans"

    def test_qsl_field_always_updated(self, store):
        store.insert_or_merge(_qso(lotw_qsl_rcvd="N"))
        _, action = store.insert_or_merge(_qso(lotw_qsl_rcvd="Y"))
        assert action == "merged"
        qsos = store.get_all()
        assert qsos[0].lotw_qsl_rcvd == "Y"

    def test_longer_grid_wins(self, store):
        store.insert_or_merge(_qso(gridsquare="JO41"))
        _, action = store.insert_or_merge(_qso(gridsquare="JO41CT"))
        assert action == "merged"
        assert store.get_all()[0].gridsquare == "JO41CT"

    def test_shorter_grid_does_not_overwrite(self, store):
        store.insert_or_merge(_qso(gridsquare="JO41CT"))
        _, action = store.insert_or_merge(_qso(gridsquare="JO41"))
        # No change — shorter should not replace longer
        assert store.get_all()[0].gridsquare == "JO41CT"

    def test_merge_extra_fields(self, store):
        q1 = _qso()
        q1.extra["app_test"] = "val1"
        store.insert_or_merge(q1)

        q2 = _qso()
        q2.extra["app_other"] = "val2"
        _, action = store.insert_or_merge(q2)
        assert action == "merged"
        qsos = store.get_all()
        assert qsos[0].extra.get("app_test") == "val1"
        assert qsos[0].extra.get("app_other") == "val2"


class TestSourceTracking:
    def test_sources_combined_on_merge(self, store):
        q1 = _qso()
        q1._source = "WSJT-X"
        store.insert_or_merge(q1)
        q2 = _qso(name="Hans")
        q2._source = "QLog"
        store.insert_or_merge(q2)
        row_source = store._conn.execute(
            "SELECT _source FROM qsos LIMIT 1"
        ).fetchone()[0]
        assert "WSJT-X" in row_source
        assert "QLog" in row_source

    def test_source_not_duplicated(self, store):
        q = _qso()
        q._source = "WSJT-X"
        store.insert_or_merge(q)
        store.insert_or_merge(q)
        row_source = store._conn.execute(
            "SELECT _source FROM qsos LIMIT 1"
        ).fetchone()[0]
        assert row_source.count("WSJT-X") == 1

    def test_source_not_in_adif_export(self, store):
        q = _qso()
        q._source = "QLog"
        store.insert_or_merge(q)
        qso = store.get_all()[0]
        assert "source" not in qso.adif_fields


class TestHasSource:
    def test_returns_false_for_unknown_source(self, store):
        assert store.has_source("QLog") is False

    def test_returns_true_after_insert(self, store):
        q = _qso()
        q._source = "QLog"
        store.insert_or_merge(q)
        assert store.has_source("QLog") is True

    def test_does_not_confuse_sources(self, store):
        q = _qso()
        q._source = "WSJT-X"
        store.insert_or_merge(q)
        assert store.has_source("QLog") is False


class TestPersistence:
    def test_qsos_survive_reopen(self, tmp_path):
        s1 = QsoStore(tmp_path / "p.db")
        s1.insert_or_merge(_qso(call="OE3ABC"))
        s1.close()

        s2 = QsoStore(tmp_path / "p.db")
        assert s2.count() == 1
        assert s2.get_all()[0].call == "OE3ABC"
        s2.close()


def test_read_cache_is_released(tmp_path, monkeypatch):
    import time as _time
    from adif_hub.core import store as store_mod

    monkeypatch.setattr(store_mod, "_CACHE_TTL_S", 0.05)
    s = store_mod.QsoStore(tmp_path / "q.db")
    assert s.get_all() == []
    assert s._read_cache
    _time.sleep(0.3)
    assert not s._read_cache
    assert s.get_all() == []
    s.close()


def _ft4_qso(mode, seconds, source):
    import datetime as dt
    q = QSO(call="IK2XDE", qso_date=dt.date(2020, 1, 3),
            time_on=dt.time(18, 55, seconds), band="80m", mode=mode)
    q._source = source
    return q


@pytest.mark.parametrize("first,second", [("FT4", "MFSK16"), ("MFSK16", "FT4")])
@pytest.mark.parametrize("sources", [("QLog", "WSJT-X"), ("WSJT-X", "QLog")])
def test_mfsk16_and_ft4_are_one_contact(tmp_path, first, second, sources):
    s = QsoStore(tmp_path / "q.db")
    s.insert_or_merge(_ft4_qso(first, 10, sources[0]))
    s.insert_or_merge(_ft4_qso(second, 50, sources[1]))
    assert [q.mode for q in s.get_all()] == ["FT4"]
    s.close()


def test_lone_mfsk16_keeps_its_mode_and_other_modes_stay_apart(tmp_path):
    s = QsoStore(tmp_path / "q.db")
    s.insert_or_merge(_ft4_qso("MFSK16", 10, "QLog"))
    s.insert_or_merge(_ft4_qso("FT8", 20, "QLog"))
    assert sorted(q.mode for q in s.get_all()) == ["FT8", "MFSK16"]
    s.close()


def test_existing_mfsk16_twins_are_merged_once(tmp_path):
    path = tmp_path / "q.db"
    s = QsoStore(path)
    s.insert_or_merge(_ft4_qso("FT4", 10, "QLog"))
    s._insert(_ft4_qso("MFSK16", 50, "Wavelog"))       # as older versions did
    s._conn.execute("PRAGMA user_version = 1")
    s._conn.commit()
    s.close()
    s = QsoStore(path)
    rows = s.get_all()
    assert [(q.mode, q._source) for q in rows] == [("FT4", "QLog+Wavelog")]
    s.close()


class TestWrongModeOnline:
    @staticmethod
    def _contact(source, mode, freq=14.0856):
        return _qso(call="7Z1DJ", mode=mode, freq=freq, rst_sent="-06",
                    rst_rcvd="-15", _source=source)

    @pytest.mark.parametrize("first,second", [
        (("QLog", "FT2"), ("QRZ.com", "FSQ")),
        (("QRZ.com", "FSQ"), ("QLog", "FT2"))])
    def test_merged_and_log_mode_wins(self, store, first, second):
        store.insert_or_merge(self._contact(*first))
        stored, action = store.insert_or_merge(self._contact(*second))
        assert (action, stored.mode, store.count()) == ("merged", "FT2", 1)

    def test_other_frequency_stays_apart(self, store):
        store.insert_or_merge(self._contact("QLog", "FT8", 14.074))
        store.insert_or_merge(self._contact("QRZ.com", "FT4", 14.080))
        assert store.count() == 2

    def test_two_logged_modes_stay_apart(self, store):
        store.insert_or_merge(self._contact("QLog", "FT2"))
        store.insert_or_merge(self._contact("WSJT-X", "FSQ"))
        assert store.count() == 2 and store.deduplicate() == 0

    def test_existing_rows_are_cleaned_up(self, store):
        store._insert(self._contact("QLog", "FT2"), tier=2)
        store._insert(self._contact("QRZ.com", "FSQ"), tier=3)
        assert store.deduplicate() == 1
        assert [q.mode for q in store.get_all()] == ["FT2"]


class TestQrzConfirmation:
    @staticmethod
    def _qrz(status, **kw):
        return _qso(_source="QRZ.com", extra={"app_qrzlog_status": status}, **kw)

    def test_confirmation_is_set_and_never_taken_back(self, store):
        store.insert_or_merge(self._qrz("N"))
        stored, action = store.insert_or_merge(self._qrz("C"))
        assert (action, stored.qrz_qsl_rcvd) == ("merged", "Y")
        stored, _ = store.insert_or_merge(self._qrz("N"))
        assert stored.qrz_qsl_rcvd == "Y"

    def test_confirm_never_inserts(self, store):
        assert store.confirm_qrz(self._qrz("C")) is None
        assert store.count() == 0
        store.insert_or_merge(self._qrz("N"))
        assert store.confirm_qrz(self._qrz("C")).qrz_qsl_rcvd == "Y"
        assert store.confirm_qrz(self._qrz("C")) is None
        assert [q.qrz_qsl_rcvd for q in store.get_all()] == ["Y"]
