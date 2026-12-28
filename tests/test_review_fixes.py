"""Delete after insert, settings kept by the dialog, QSL status never lost."""

import os
import sqlite3
from datetime import date, time

import pytest

from adif_hub.core.qlog_writer import write_qsos_to_qlog
from adif_hub.core.qso import QSO
from adif_hub.core.store import QsoStore


@pytest.fixture
def store(tmp_path):
    return QsoStore(tmp_path / "test.db", time_window_s=120)


def _qso(**kwargs) -> QSO:
    values = dict(call="DL1ABC", band="20m", mode="FT8",
                  qso_date=date(2024, 6, 1), time_on=time(12, 0, 0))
    values.update(kwargs)
    return QSO(**values)


def test_freshly_inserted_qso_can_be_deleted(store):
    qso, _ = store.insert_or_merge(_qso())
    assert qso._db_id is not None
    assert store.delete([qso._db_id]) == 1
    assert store.count() == 0


@pytest.mark.parametrize("old,new,expected", [
    ("Y", "N", "Y"), ("V", "Y", "V"), ("N", "Y", "Y"), ("Y", "M", "M"),
])
def test_merge_never_takes_back_status(store, old, new, expected):
    store.insert_or_merge(_qso(lotw_qsl_rcvd=old))
    store.insert_or_merge(_qso(lotw_qsl_rcvd=new))
    assert store.get_all()[0].lotw_qsl_rcvd == expected


@pytest.mark.parametrize("old,expected", [("N", "Y"), ("I", "I")])
def test_qlog_receives_confirmation(tmp_path, old, expected):
    db = tmp_path / "qlog.db"
    qso = _qso(lotw_qsl_rcvd="Y")
    with sqlite3.connect(db) as conn:
        from adif_hub.core.qlog_writer import qso_to_contacts_row
        columns = list(qso_to_contacts_row(qso))
        conn.execute("CREATE TABLE contacts (id INTEGER PRIMARY KEY, %s)"
                     % ", ".join(f'"{c}"' for c in columns))
    write_qsos_to_qlog([_qso(lotw_qsl_rcvd=old)], db)
    write_qsos_to_qlog([qso], db)
    with sqlite3.connect(db) as conn:
        rows = conn.execute("SELECT lotw_qsl_rcvd FROM contacts").fetchall()
    assert rows == [(expected,)]


def test_config_dialog_keeps_settings_without_a_field():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtWidgets import QApplication
    from adif_hub.gui.config_dialog import ConfigDialog

    app = QApplication.instance() or QApplication([])
    cfg = {
        "sources": {"adif_files": [{"path": "/x.adi", "custom": 1}]},
        "outputs": {
            "adif_file": {"manual": True},
            "uaac": {"manual": True},
            "lotw_upload": {"passphrase": "p", "batch_size": 7},
            "udp_feed": {"targets": [{"host": "a", "port": 5000},
                                     {"host": "b", "port": 5001}]},
        },
    }
    saved = ConfigDialog(cfg)._save()
    out = saved["outputs"]
    assert out["adif_file"]["manual"] and out["uaac"]["manual"]
    assert (out["lotw_upload"]["passphrase"], out["lotw_upload"]["batch_size"]) == ("p", 7)
    assert out["udp_feed"]["targets"] == cfg["outputs"]["udp_feed"]["targets"]
    assert saved["sources"]["adif_files"][0]["custom"] == 1
