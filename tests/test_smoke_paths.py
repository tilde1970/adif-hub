"""Paths that crashed in v0.9.29 although every other test passed."""

import os
import socket
import time

import pytest

from adif_hub.core.hub import AdifHub, SourceStatus
from adif_hub.sources.mshv import MshvSource
from adif_hub.sources.wsjtx import WsjtxSource


@pytest.mark.parametrize("source_class", [WsjtxSource, MshvSource])
def test_udp_listener_runs(tmp_path, source_class):
    hub = AdifHub(tmp_path / "q.db")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    source = source_class(hub, host="127.0.0.1", port=port)
    source.start()
    try:
        deadline = time.monotonic() + 3
        while (hub.get_source_status(source.source_id)[0] != SourceStatus.ACTIVE
               and time.monotonic() < deadline):
            time.sleep(0.01)
        assert hub.get_source_status(source.source_id)[0] == SourceStatus.ACTIVE
        assert source._thread.is_alive()
    finally:
        source.stop()


def test_ok_in_the_configuration_dialog(tmp_path, monkeypatch):
    pytest.importorskip("PyQt6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtWidgets import QApplication

    import main
    from adif_hub.core import secrets
    from adif_hub.gui import config_dialog
    from adif_hub.gui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(secrets, "is_available", lambda: False)
    monkeypatch.setattr(secrets, "delete", lambda path: None)
    monkeypatch.setattr(main, "setup_logging", lambda cfg: None)
    monkeypatch.setattr(config_dialog.ConfigDialog, "exec", lambda self: 1)
    monkeypatch.setattr(MainWindow, "_show_first_run_warning", lambda self: None)
    monkeypatch.setattr(MainWindow, "_apply_config", lambda self, cfg: None)
    window = MainWindow(AdifHub(tmp_path / "q.db"), config={},
                        config_path=tmp_path / "config.yaml")
    window._on_configure()
    assert (tmp_path / "config.yaml").exists()
    window.deleteLater()
    assert app
