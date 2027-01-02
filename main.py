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

from adif_hub.core import backup
from adif_hub.core.hub import AdifHub
from adif_hub.builder import build_sources, build_outputs

_DEFAULT_CONFIG = Path.home() / ".config" / "adif_hub" / "config.yaml"
_FALLBACK_CONFIG = Path(__file__).parent / "config" / "config.yaml"


def load_config(path: Path) -> dict:
    if path.exists():
        with path.open() as fh:
            return yaml.safe_load(fh) or {}
    return {}


def _migrate_and_resolve_secrets(cfg: dict, path: Path) -> dict:
    """One-time migration of plaintext secrets into the OS keyring.

    If the loaded config contains non-empty secret fields and a keyring
    backend is available, write them to the keyring, blank them in the
    YAML, and save the scrubbed YAML back.  Then return the in-memory cfg
    with secrets re-resolved from the keyring for the current session.

    When the keyring is unavailable this is a no-op and cfg passes through
    unchanged — the app keeps using plaintext like before.
    """
    from adif_hub.core import secrets
    if not secrets.is_available():
        return cfg
    scrubbed, moved = secrets.strip_and_persist(cfg)
    if moved and path.exists():
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("w", encoding="utf-8") as fh:
                yaml.dump(scrubbed, fh, default_flow_style=False,
                          allow_unicode=True)
            logging.getLogger(__name__).info(
                "Migrated %d secret(s) from %s into OS keyring", moved, path)
        except OSError as exc:
            logging.getLogger(__name__).warning(
                "Could not rewrite %s after secret migration: %s", path, exc)
    import time
    t0 = time.monotonic()
    resolved = secrets.resolve(scrubbed if moved else cfg)
    logging.getLogger(__name__).info(
        "Secrets resolved from OS keyring in %.2fs", time.monotonic() - t0)
    return resolved


def _bootstrap_config(user_path: Path, fallback_path: Path) -> dict:
    """Return config dict and ensure the user config file exists.

    If the user config file is missing, the fallback template is copied there
    so that subsequent GUI saves (toggle buttons, column changes, …) have a
    proper file to update.
    """
    cfg = load_config(user_path)
    if not cfg:
        cfg = load_config(fallback_path)
        if cfg and fallback_path.exists():
            user_path.parent.mkdir(parents=True, exist_ok=True)
            import shutil
            shutil.copy2(fallback_path, user_path)
    return cfg


_DEFAULT_LOG_FILE = Path.home() / ".local" / "share" / "adif_hub" / "adif_hub.log"


def setup_logging(cfg: dict) -> Path:
    """Configure logging.  Returns the path of the active log file."""
    log_cfg = cfg.get("logging", {})
    level = getattr(logging, log_cfg.get("level", "INFO").upper(), logging.INFO)
    fmt = "%(asctime)s %(levelname)-8s %(name)s  %(message)s"

    root = logging.getLogger()
    # Always update the root level so GUI config changes take effect at runtime
    root.setLevel(level)

    if not root.handlers:
        # First call: set up handlers
        handlers: list[logging.Handler] = [logging.StreamHandler()]
        log_file_str = log_cfg.get("file")
        log_file: Path = (
            Path(log_file_str).expanduser() if log_file_str else _DEFAULT_LOG_FILE
        )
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
    else:
        # Subsequent calls (config reload from GUI): just update the level
        for h in root.handlers:
            h.setLevel(level)
        # Determine the file path from the existing RotatingFileHandler
        for h in root.handlers:
            if isinstance(h, logging.handlers.RotatingFileHandler):
                log_file = Path(h.baseFilename)
                break
        else:
            log_file = _DEFAULT_LOG_FILE

    return log_file



def main() -> None:
    parser = argparse.ArgumentParser(description="ADIF Hub")
    parser.add_argument("--config", type=Path, default=None)
    parser.add_argument("--no-gui", action="store_true",
                        help="Run without GUI (headless mode)")
    parser.add_argument("--log-level",
                        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
                        default=None,
                        help="Override log level from config")
    args = parser.parse_args()

    config_path = args.config or _DEFAULT_CONFIG
    if args.config:
        cfg = load_config(config_path)
    else:
        cfg = _bootstrap_config(config_path, _FALLBACK_CONFIG)

    if args.log_level:
        cfg.setdefault("logging", {})["level"] = args.log_level

    log_file = setup_logging(cfg)
    log = logging.getLogger(__name__)
    log.info("ADIF Hub starting (config: %s)", config_path)

    # Move any plaintext secrets from config.yaml into the OS keyring,
    # then fill the runtime cfg with the keyring values.
    cfg = _migrate_and_resolve_secrets(cfg, config_path)

    store_cfg = cfg.get("store", {})
    db_path = Path(store_cfg.get("db_path",
                   "~/.local/share/adif_hub/qsos.db")).expanduser()
    time_window_s = store_cfg.get("dedup_window_s", 120)
    # Both before the database is opened and before any source runs.
    if not backup.run_requested_rebuild(db_path):
        backup.daily_backup(db_path)
    hub = AdifHub(db_path=db_path, time_window_s=time_window_s)
    hub.start()

    import time as _time
    _t = _time.monotonic()
    outputs = build_outputs(cfg, hub)
    sources = build_sources(cfg, hub)
    log.debug("build_outputs+build_sources: %.2fs", _time.monotonic() - _t)

    if args.no_gui:
        log.info("Running headless — press Ctrl+C to stop")
        # As switched in the window last time; a config that never saw the
        # window starts everything.
        ui = cfg.get("ui", {})
        on_sources = ui.get("enabled_sources")
        on_outputs = ui.get("enabled_outputs")
        for source in sources:
            if on_sources is None or source.source_id in on_sources:
                source.start()
        # Activate outputs (triggers deferred initial sync for outputs like Wavelog).
        for output in outputs:
            enabled = on_outputs is None or output.output_id in on_outputs
            if not enabled:
                hub.remove_output(output.handle)
            output.set_enabled(enabled)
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

    _t = _time.monotonic()
    app = QApplication(sys.argv)
    log.debug("QApplication(): %.2fs", _time.monotonic() - _t)
    app.setApplicationName("ADIF Hub")
    app.setOrganizationName("Ham Radio")

    # German texts for Qt's own buttons (OK, Abbrechen, Ja, Nein …)
    from PyQt6.QtCore import QLibraryInfo, QTranslator
    translator = QTranslator(app)
    if translator.load("qtbase_de", QLibraryInfo.path(
            QLibraryInfo.LibraryPath.TranslationsPath)):
        app.installTranslator(translator)

    _t = _time.monotonic()
    from adif_hub.resources.icon import make_icon
    app.setWindowIcon(make_icon(256))
    log.debug("make_icon(): %.2fs", _time.monotonic() - _t)
    # Tray availability (QSystemTrayIcon.isSystemTrayAvailable()) is checked
    # inside MainWindow._build_tray(), deferred until after the window is
    # shown — on some Linux desktops that D-Bus probe can block for several
    # seconds, and it must not delay the first paint.

    _t = _time.monotonic()
    window = MainWindow(hub, sources, outputs=outputs, config=cfg,
                        config_path=config_path, log_file=log_file)
    log.debug("MainWindow(): %.2fs", _time.monotonic() - _t)
    window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
