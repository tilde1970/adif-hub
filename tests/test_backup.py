import datetime as dt

from adif_hub.core import backup
from adif_hub.core.qso import QSO
from adif_hub.core.store import QsoStore


def _db(tmp_path, call="DL1AAA"):
    path = tmp_path / "qsos.db"
    store = QsoStore(path)
    if call:
        store.insert_or_merge(QSO(call=call, qso_date=dt.date(2026, 1, 1),
                                  time_on=dt.time(1, 0), band="20m", mode="FT8"))
    store.close()
    return path


def _count(path):
    store = QsoStore(path)
    try:
        return store.count()
    finally:
        store.close()


def test_backup_keeps_the_newest(tmp_path):
    db = _db(tmp_path)
    made = [backup.backup_database(db) for _ in range(backup.KEEP + 2)]
    assert backup._backups(db) == made[-backup.KEEP:]
    assert _count(made[-1]) == 1


def test_daily_backup_once_and_never_of_an_empty_database(tmp_path):
    empty = _db(tmp_path, call="")
    backup.daily_backup(empty)
    assert backup._backups(empty) == []
    db = _db(tmp_path)
    backup.daily_backup(db)
    backup.daily_backup(db)
    assert len(backup._backups(db)) == 1


def test_rebuild_only_on_request_and_keeps_upload_tracking(tmp_path):
    db = _db(tmp_path)
    for name in (*backup.FETCH_MARKERS, "wavelog_uploaded.db", "pending_uploads.db"):
        (tmp_path / name).write_text("1")
    assert not backup.run_requested_rebuild(db, tmp_path)
    backup.request_rebuild(db)
    assert backup.run_requested_rebuild(db, tmp_path)
    assert not db.exists()
    left = {n: (tmp_path / n).read_text() for n in backup.FETCH_MARKERS
            if (tmp_path / n).exists()}
    assert left == {"lotw_since.txt": "1970-01-01", "eqsl_since.txt": "1970-01-01"}
    assert (tmp_path / "wavelog_uploaded.db").exists()
    assert (tmp_path / "pending_uploads.db").exists()
    assert _count(backup._backups(db)[-1]) == 1
    assert not backup.run_requested_rebuild(db, tmp_path)


def test_rebuild_deletes_nothing_without_a_backup(tmp_path, monkeypatch):
    db = _db(tmp_path)

    def fail(path, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(backup, "backup_database", fail)
    backup.request_rebuild(db)
    assert not backup.run_requested_rebuild(db, tmp_path)
    assert _count(db) == 1


def test_daily_copies_leave_the_safety_copies(tmp_path):
    db = _db(tmp_path)
    safety = backup.backup_database(db, before_change=True)
    for _ in range(backup.KEEP + 2):
        backup.backup_database(db)
    assert safety.exists()
    assert len(backup._backups(db)) == backup.KEEP + 1
