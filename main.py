#!/usr/bin/env python3
"""ADIF Hub — entry point.

Usage:
    python main.py [--config /path/to/config.yaml] [--no-gui]
"""

from __future__ import annotations

import argparse
import logging
import logging.handlers
import sys
from pathlib import Path

import yaml

from adif_hub.core.hub import AdifHub
from adif_hub.sources.wsjtx import WsjtxSource
from adif_hub.sources.fldigi import FldigiSource
from adif_hub.sources.cqrlog import CqrlogSource
from adif_hub.sources.qlog import QlogSource
from adif_hub.sources.adif_file import AdifFileSource
from adif_hub.sources.lotw_eqsl import LotwSource, EqslSource
from adif_hub.outputs.adif_writer import AdifFileOutput
from adif_hub.outputs.udp_feed import UdpFeedOutput
from adif_hub.outputs.uaac import UaacOutput
from adif_hub.outputs.lotw_upload import LotwUploadOutput

_DEFAULT_CONFIG = Path.home() / ".config" / "adif_hub" / "config.yaml"
_FALLBACK_CONFIG = Path(__file__).parent / "config" / "config.yaml"


def load_config(path: Path) -> dict:
    if path.exists():
        with path.open() as fh:
            return yaml.safe_load(fh) or {}
    return {}


def setup_logging(cfg: dict) -> None:
    log_cfg = cfg.get("logging", {})
    level = getattr(logging, log_cfg.get("level", "INFO").upper(), logging.INFO)
    fmt = "%(asctime)s %(levelname)-8s %(name)s  %(message)s"
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    log_file = log_cfg.get("file")
    if log_file:
        log_file = Path(log_file).expanduser()
        log_file.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(
            logging.handlers.RotatingFileHandler(
                log_file,
                maxBytes=log_cfg.get("max_bytes", 5_242_880),
                backupCount=log_cfg.get("backup_count", 3),
                encoding="utf-8",
            )
        )
    logging.basicConfig(level=level, format=fmt, handlers=handlers)


def build_sources(cfg: dict, hub: AdifHub) -> list:
    sources = []
    src = cfg.get("sources", {})

    # WSJT-X
    w = src.get("wsjtx", {})
    if w.get("enabled", True):
        sources.append(WsjtxSource(hub,
                                   host=w.get("host", "0.0.0.0"),
                                   port=w.get("port", 2237)))

    # FLdigi
    f = src.get("fldigi", {})
    if f.get("enabled", False):
        sources.append(FldigiSource(hub,
                                    log_path=Path(f.get("log_path",
                                        "~/.fldigi/logs/fldigi.adif")).expanduser(),
                                    poll_interval=f.get("poll_interval", 1.0)))

    # CQRLOG
    c = src.get("cqrlog", {})
    if c.get("enabled", False):
        sources.append(CqrlogSource(hub,
                                    host=c.get("host", "127.0.0.1"),
                                    port=c.get("port", 3306),
                                    user=c.get("user", "cqrlog"),
                                    password=c.get("password", ""),
                                    database=c.get("database", "cqrlog"),
                                    poll_interval=c.get("poll_interval", 5.0)))

    # QLog
    q = src.get("qlog", {})
    if q.get("enabled", False):
        sources.append(QlogSource(hub,
                                  db_path=Path(q.get("db_path",
                                      "~/.local/share/qlog/qlog.db")).expanduser(),
                                  poll_interval=q.get("poll_interval", 5.0)))

    # ADIF files
    for af in src.get("adif_files", []):
        if af.get("enabled", False) and af.get("path"):
            sources.append(AdifFileSource(hub,
                                          file_path=Path(af["path"]).expanduser(),
                                          one_shot=af.get("one_shot", True)))

    # LoTW
    lt = src.get("lotw", {})
    if lt.get("enabled", False):
        sources.append(LotwSource(hub,
                                  username=lt.get("username", ""),
                                  password=lt.get("password", ""),
                                  qsl_only=lt.get("qsl_only", True),
                                  since_days=lt.get("since_days", 30),
                                  poll_hours=lt.get("poll_hours", 6.0)))

    # eQSL
    eq = src.get("eqsl", {})
    if eq.get("enabled", False):
        sources.append(EqslSource(hub,
                                  username=eq.get("username", ""),
                                  password=eq.get("password", ""),
                                  since_days=eq.get("since_days", 30),
                                  poll_hours=eq.get("poll_hours", 6.0)))

    return sources


def build_outputs(cfg: dict, hub: AdifHub) -> list:
    outputs = []
    out = cfg.get("outputs", {})

    # ADIF file
    a = out.get("adif_file", {})
    if a.get("enabled", True):
        path = Path(a.get("path", "~/adif_hub_log.adi")).expanduser()
        o = AdifFileOutput(path)
        hub.add_output(o.handle)
        outputs.append(o)

    # UDP feed
    u = out.get("udp_feed", {})
    if u.get("enabled", True):
        targets = [(t["host"], t["port"])
                   for t in u.get("targets", [{"host": "127.0.0.1", "port": 2238}])]
        o = UdpFeedOutput(targets)
        hub.add_output(o.handle)
        outputs.append(o)

    # UAAC
    ua = out.get("uaac", {})
    if ua.get("enabled", False):
        path = Path(ua.get("path", "~/adif_hub_uaac.adi")).expanduser()
        o = UaacOutput(path)
        hub.add_output(o.handle)
        outputs.append(o)

    # LoTW upload
    ltu = out.get("lotw_upload", {})
    if ltu.get("enabled", False):
        o = LotwUploadOutput(
            station_location=ltu.get("station_location", "Home"),
            tqsl_path=ltu.get("tqsl_path", "tqsl"),
            batch_size=ltu.get("batch_size", 1),
        )
        hub.add_output(o.handle)
        outputs.append(o)

    return outputs


def main() -> None:
    parser = argparse.ArgumentParser(description="ADIF Hub")
    parser.add_argument("--config", type=Path, default=None)
    parser.add_argument("--no-gui", action="store_true",
                        help="Run without GUI (headless mode)")
    args = parser.parse_args()

    config_path = args.config or _DEFAULT_CONFIG
    cfg = load_config(config_path)
    if not cfg:
        cfg = load_config(_FALLBACK_CONFIG)

    setup_logging(cfg)
    log = logging.getLogger(__name__)
    log.info("ADIF Hub starting (config: %s)", config_path)

    hub = AdifHub()
    hub.start()

    outputs = build_outputs(cfg, hub)
    sources = build_sources(cfg, hub)

    for source in sources:
        source.start()

    if args.no_gui:
        log.info("Running headless — press Ctrl+C to stop")
        try:
            import time
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            pass
        finally:
            for source in sources:
                source.stop()
            hub.stop()
        return

    # GUI mode
    from PyQt6.QtWidgets import QApplication
    from adif_hub.gui.main_window import MainWindow

    app = QApplication(sys.argv)
    app.setApplicationName("ADIF Hub")
    app.setOrganizationName("Ham Radio")
    app.setQuitOnLastWindowClosed(False)  # allow minimise-to-tray

    window = MainWindow(hub, sources, config=cfg, config_path=config_path)
    window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
