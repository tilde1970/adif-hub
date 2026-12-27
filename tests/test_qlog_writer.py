import datetime as dt
import sqlite3

import pytest

from adif_hub.core import qlog_writer as qw
from adif_hub.core.qso import QSO


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "qlog.db"
    cols = sorted(set(qw.qso_to_contacts_row(QSO(call="X"))) | {
        "start_time", "band", "mode", "submode", "name", "name_intl", "qth",
        "qth_intl", "gridsquare", "cont", "country", "comment"})
    with sqlite3.connect(path) as c:
        c.execute("CREATE TABLE contacts (id INTEGER PRIMARY KEY, %s)"
                  % ", ".join(f'"{x}"' for x in cols))
        c.execute("INSERT INTO contacts (callsign,start_time,band,mode,submode,name,name_intl,gridsquare) "
                  "VALUES ('F5NNN','2026-12-26T17:27:30.000+00:00','30m','MFSK','FT4','Eric','Eric','IN94OT')")
    return path


def _qso(seconds=30, **kw):
    kw.setdefault("band", "30m")
    return QSO(call="F5NNN", qso_date=dt.date(2026, 12, 26),
               time_on=dt.time(17, 27, seconds), mode="FT4", **kw)


def _rows(db):
    with sqlite3.connect(db) as c:
        return c.execute("SELECT start_time,name,name_intl,qth,gridsquare FROM contacts").fetchall()


@pytest.mark.parametrize("seconds", [30, 45])
def test_existing_contact_is_not_duplicated(db, seconds):
    assert qw.write_qsos_to_qlog([_qso(seconds, qth="Nice")], db)[:3] == (0, 1, 0)
    assert _rows(db) == [("2026-12-26T17:27:30.000+00:00", "Eric", "Eric", "Nice", "IN94OT")]


def test_other_band_is_a_new_contact(db):
    assert qw.write_qsos_to_qlog([_qso(45, band="20m")], db)[0] == 1


def test_overwrite_only_what_was_confirmed(db):
    qso = _qso(name="Eric PERE", qth="Nice", gridsquare="in94")
    changes = qw.plan_overwrites([qso], db)
    # empty QTH is filled by the normal write, a shorter locator is ignored
    assert [(c["field"], c["old"], c["new"]) for c in changes] == [("name", "Eric", "Eric PERE")]
    assert _rows(db)[0][1] == "Eric"            # planning changes nothing
    assert qw.apply_overwrites(changes, db) == 1
    assert _rows(db)[0][1:3] == ("Eric PERE", "Eric PERE")
    assert qw.apply_overwrites(changes, db) == 0   # value no longer as shown


def test_backup_contains_wal_content(db):
    writer = sqlite3.connect(db)
    writer.execute("PRAGMA journal_mode=WAL")
    writer.execute("PRAGMA wal_autocheckpoint=0")
    writer.execute("UPDATE contacts SET name='neu'")
    writer.commit()
    copy = qw.backup_qlog_db(db)
    assert sqlite3.connect(copy).execute("SELECT name FROM contacts").fetchone() == ("neu",)
    writer.close()


def test_mfsk16_matches_qlogs_ft4(db):
    qso = _qso(45)
    qso.mode = "MFSK16"
    assert qw.write_qsos_to_qlog([qso], db)[0] == 0


def test_encoding_fix_in_all_columns(db):
    with sqlite3.connect(db) as c:
        c.execute("UPDATE contacts SET name='STÃ‰PHANE', name_intl='STÃƒâ€°PHANE', "
                  "qth='OlÃ©ro', comment='fine'")
    changes = qw.plan_encoding_fixes(db)
    assert {(x["field"], x["new"], len(x["columns"])) for x in changes} == {
        ("name", "STÉPHANE", 2), ("qth", "Oléro", 1)}
    assert qw.apply_overwrites(changes, db) == 2
    assert _rows(db)[0][1:4] == ("STÉPHANE", "STÉPHANE", "Oléro")
    assert qw.plan_encoding_fixes(db) == []
