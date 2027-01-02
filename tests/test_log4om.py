"""Log4OM 2 database: one timestamp column, kHz, JSON confirmations, text key."""
import datetime as dt
import sqlite3
import time

from adif_hub.core.hub import AdifHub
from adif_hub.sources.log4om import Log4omSource


def _add(conn, qsoid, call, stamp, confirmations=""):
    conn.execute(
        "INSERT INTO Log (qsoid, callsign, band, mode, qsodate, qsoenddate, freq,"
        " stationcallsign, mygridsquare, qsoconfirmations) "
        "VALUES (?,?,'20m','FT8',?,?,14074,'DL4ABC/P','JO33',?)",
        (qsoid, call, stamp, stamp, confirmations))
    conn.commit()


def _wait(cond):
    end = time.monotonic() + 5
    while not cond() and time.monotonic() < end:
        time.sleep(0.02)
    return cond()


def test_history_and_live(tmp_path):
    path = tmp_path / "log.SQLite"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE Log (qsoid VARCHAR(17) NOT NULL UNIQUE, callsign, band,"
        " mode, qsodate DATETIME, qsoenddate DATETIME, freq, stationcallsign,"
        " mygridsquare, qsoconfirmations TEXT,"
        " PRIMARY KEY (band, callsign, mode, qsodate))")
    _add(conn, "20261230120015000", "K1ABC", "2026-12-30 12:00:15Z",
         '[{"CT":"LOTW","S":"Yes","R":"No"},{"CT":"QSL","S":"No","R":"Yes"}]')

    hub = AdifHub(db_path=tmp_path / "q.db")
    hub.start()
    source = Log4omSource(hub, path, poll_interval=0.05)
    source.start()
    try:
        assert _wait(lambda: hub.store.count() == 1)
        qso = hub.store.get_all()[0]
        assert (qso.qso_date, qso.time_on) == (dt.date(2026, 12, 30), dt.time(12, 0, 15))
        assert qso.time_off == dt.time(12, 0, 15)
        assert qso.freq == 14.074
        assert (qso.station_callsign, qso.my_gridsquare) == ("DL4ABC/P", "JO33")
        assert (qso.lotw_qsl_sent, qso.lotw_qsl_rcvd) == ("Y", "")
        assert (qso.qsl_sent, qso.qsl_rcvd) == ("", "Y")

        # a lower key, and the same station an hour later
        _add(conn, "20261230000000000", "K1ABC", "2026-12-30 13:00:00Z")
        assert _wait(lambda: hub.store.count() == 2)

        # the last one deleted, another logged: SQLite reuses the rowid
        conn.execute("DELETE FROM Log WHERE qsoid='20261230000000000'")
        _add(conn, "20261230140000000", "K2XYZ", "2026-12-30 14:00:00Z")
        assert _wait(lambda: hub.store.count() == 3)
    finally:
        source.stop()
        hub.stop()


def test_zero_defaults_are_empty():
    from adif_hub.sources.log4om import _row_to_qso

    columns = {"callsign": "call", "cqzone": "cqz", "dxcc": "dxcc",
               "freq": "freq", "k_index": "k_index"}
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    row = conn.execute("SELECT 'K1ABC' callsign, 0 cqzone, '0' dxcc, 0.0 freq,"
                       " 0 k_index").fetchone()
    qso = _row_to_qso(row, columns)
    assert not qso.cqz and not qso.dxcc and not qso.freq
    assert str(qso.k_index or qso.extra.get("k_index")) == "0"
