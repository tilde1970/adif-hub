"""Unfinished ADIF records, snapshot writing, restarted log sources."""
import datetime as dt
import sqlite3
import threading
import time

import pytest

from adif_hub.core.adif_parser import (AdifParser, AdifWriter, complete_size,
                                       read_new_records)
from adif_hub.core.hub import AdifHub
from adif_hub.core.qso import QSO
from adif_hub.sources.log4om import Log4omSource


def test_half_written_record_waits(tmp_path):
    path = tmp_path / "log.adi"
    path.write_bytes(b"<call:6>DL1AAA <eor>\n<call:6>DL2B")
    assert [q.call for q in AdifParser.stream_file(path, complete_only=True)] == ["DL1AAA"]
    pos = complete_size(path)
    assert read_new_records(path, pos) == ("", pos)
    with path.open("ab") as fh:
        fh.write(b"BB <eor>\n")
    text, _ = read_new_records(path, pos)
    assert [q.call for q in AdifParser.stream_string(text)] == ["DL2BBB"]


def test_failed_export_keeps_the_old_file(tmp_path):
    path = tmp_path / "out.adi"
    path.write_text("old")

    def qsos():
        yield QSO(call="DL1AAA", qso_date=dt.date(2026, 1, 1))
        raise OSError("disk full")

    with pytest.raises(OSError):
        AdifWriter.write_file(path, qsos())
    assert path.read_text() == "old" and list(tmp_path.iterdir()) == [path]


def test_restarted_log_source_releases_the_barrier(tmp_path):
    path = tmp_path / "log.db"
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE Log (qsoid PRIMARY KEY, callsign, qsodate)")
    hub = AdifHub(db_path=tmp_path / "q.db")
    hub.start()
    source = Log4omSource(hub, path, poll_interval=0.05)
    try:
        for _ in range(2):
            source.start()
            done = threading.Event()
            time.sleep(0.1)
            hub.on_loading_complete(done.set)
            assert done.wait(5)
            source.stop()
    finally:
        hub.stop()
