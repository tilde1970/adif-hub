"""The initial HRDLog sync must be throttled (upload_delay)."""

from adif_hub.outputs import hrdlog_upload

from tests.test_wavelog_status import _qso, _wait, hub  # noqa: F401


def test_initial_sync_queues_stored_qsos_as_bulk(monkeypatch, tmp_path, hub):  # noqa: F811
    monkeypatch.setattr(hrdlog_upload, "_STATE_DIR", tmp_path)
    hub.store.insert_or_merge(_qso("DL1AAA"))
    out = hrdlog_upload.HrdlogUploadOutput(hub, "DL4YM", "code")
    queued = []
    out._enqueue = queued.append
    out._schedule_initial_sync()
    assert [q._live for q in queued] == [False]


def test_duplicate_after_timeout_is_logged(monkeypatch, tmp_path, hub, caplog):  # noqa: F811
    monkeypatch.setattr(hrdlog_upload, "_STATE_DIR", tmp_path)
    monkeypatch.setattr(hrdlog_upload, "_TIMEOUT_WAIT", 0)
    caplog.set_level("INFO", logger=hrdlog_upload.__name__)
    out = hrdlog_upload.HrdlogUploadOutput(hub, "DL4YM", "code")
    results = iter(["timeout", "duplicate"])
    out._post = lambda q: next(results)
    out._enqueue(_qso("DL1AAA"))
    assert _wait(lambda: "nach Timeout bereits vorhanden" in caplog.text)
