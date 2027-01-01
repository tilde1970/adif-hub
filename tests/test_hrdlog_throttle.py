"""The initial HRDLog sync must be throttled (upload_delay)."""

from adif_hub.outputs import hrdlog_upload

from tests.test_wavelog_status import _qso, hub  # noqa: F401


def test_initial_sync_queues_stored_qsos_as_bulk(monkeypatch, tmp_path, hub):  # noqa: F811
    monkeypatch.setattr(hrdlog_upload, "_STATE_DIR", tmp_path)
    hub.store.insert_or_merge(_qso("DL1AAA"))
    out = hrdlog_upload.HrdlogUploadOutput(hub, "DL4YM", "code")
    queued = []
    out._enqueue = queued.append
    out._schedule_initial_sync()
    assert [q._live for q in queued] == [False]
