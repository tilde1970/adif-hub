"""Build sources and outputs from a config dict.

Extracted from main.py so both the entry point and the GUI can call
build_sources() / build_outputs() after a config change.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING

from .core.hub import AdifHub

if TYPE_CHECKING:
    from .sync.peer import PeerSyncServer

log = logging.getLogger(__name__)


def build_sources(cfg: dict, hub: AdifHub) -> list:
    from .sources.wsjtx import WsjtxSource
    from .sources.mshv import MshvSource
    from .sources.fldigi import FldigiSource, log_path as fldigi_log
    from .sources.cqrlog import CqrlogSource
    from .sources.qlog import QlogSource
    from .sources.adif_file import AdifFileSource
    from .sources.lotw_eqsl import LotwSource, EqslSource
    from .sources.qrz_logbook import QrzLogbookSource
    from .sources.log4om import Log4omSource
    from .sources.wavelog import WavelogSource

    sources = []
    src = cfg.get("sources", {})

    w = src.get("wsjtx", {})
    if w.get("enabled", True):
        sources.append(WsjtxSource(hub,
                                   host=w.get("host", "0.0.0.0"),
                                   port=w.get("port", 2237)))

    # WSJT-X ADIF file watch
    wa = src.get("wsjtx_adif", {})
    if wa.get("enabled", False):
        sources.append(AdifFileSource(hub,
                                      file_path=Path(wa.get(
                                          "path",
                                          "~/.local/share/WSJT-X/wsjtx_log.adi"
                                      )).expanduser(),
                                      one_shot=False,
                                      source_id="wsjtx_adif",
                                      label="WSJT-X ADIF"))

    m = src.get("mshv", {})
    if m.get("enabled", False):
        sources.append(MshvSource(hub,
                                  host=m.get("host", "0.0.0.0"),
                                  port=m.get("port", 2237)))

    # MSHV ADIF file watch
    ma = src.get("mshv_adif", {})
    if ma.get("enabled", False):
        sources.append(AdifFileSource(hub,
                                      file_path=Path(ma.get(
                                          "path",
                                          "~/MSHV/log/mshvlog.adi"
                                      )).expanduser(),
                                      one_shot=False,
                                      source_id="mshv_adif",
                                      label="MSHV ADIF"))

    f = src.get("fldigi", {})
    if f.get("enabled", False):
        sources.append(FldigiSource(hub,
                                    log_path=fldigi_log(f.get("log_path")),
                                    poll_interval=f.get("poll_interval", 1.0)))

    c = src.get("cqrlog", {})
    if c.get("enabled", False):
        port = c.get("port", 64000)
        database = c.get("database", "cqrlog001")
        if database == "cqrlog":        # old defaults, never a CQRLOG log
            database = "cqrlog001"
            if port == 3306:
                port = 64000
        sources.append(CqrlogSource(hub,
                                    host=c.get("host", "127.0.0.1"),
                                    port=port,
                                    user=c.get("user", "cqrlog"),
                                    password=c.get("password") or "cqrlog",
                                    database=database,
                                    poll_interval=c.get("poll_interval", 5.0)))

    q = src.get("qlog", {})
    if q.get("enabled", False):
        sources.append(QlogSource(hub,
                                  db_path=Path(q.get("db_path",
                                      "~/.local/share/qlog/qlog.db")).expanduser(),
                                  poll_interval=q.get("poll_interval", 5.0)))

    for af in src.get("adif_files", []):
        if af.get("enabled", False) and af.get("path"):
            sources.append(AdifFileSource(hub,
                                          file_path=Path(af["path"]).expanduser(),
                                          one_shot=af.get("one_shot", True)))

    lt = src.get("lotw", {})
    if lt.get("enabled", False):
        sources.append(LotwSource(hub,
                                  username=lt.get("username", ""),
                                  password=lt.get("password", ""),
                                  qsl_only=lt.get("qsl_only", True),
                                  poll_hours=lt.get("poll_hours", 6.0)))

    eq = src.get("eqsl", {})
    if eq.get("enabled", False):
        sources.append(EqslSource(hub,
                                  username=eq.get("username", ""),
                                  password=eq.get("password", ""),
                                  poll_hours=eq.get("poll_hours", 6.0)))

    qrz_lb = src.get("qrz_logbook", {})
    if qrz_lb.get("enabled", False) and qrz_lb.get("api_key"):
        sources.append(QrzLogbookSource(hub,
                                        api_key=qrz_lb["api_key"],
                                        callsign=qrz_lb.get("callsign", ""),
                                        poll_hours=qrz_lb.get("poll_hours", 6.0)))

    l4om = src.get("log4om", {})
    if l4om.get("enabled", False) and l4om.get("db_path"):
        sources.append(Log4omSource(hub,
                                    db_path=Path(l4om["db_path"]).expanduser(),
                                    poll_interval=l4om.get("poll_interval", 5.0),
                                    table_name=l4om.get("table_name", "")))

    wl_src = src.get("wavelog", {})
    if wl_src.get("enabled", False) and wl_src.get("base_url") and wl_src.get("api_key"):
        sources.append(WavelogSource(
            hub,
            base_url=wl_src["base_url"],
            api_key=wl_src["api_key"],
            station_id=wl_src.get("station_id", 1),
            verify_ssl=wl_src.get("verify_ssl", True),
            poll_hours=wl_src.get("poll_hours", 6.0),
        ))

    return sources


def build_outputs(cfg: dict, hub: AdifHub) -> list:
    from .outputs.adif_writer import AdifFileOutput
    from .outputs.udp_feed import UdpFeedOutput
    from .outputs.uaac import UaacOutput
    from .outputs.lotw_upload import LotwUploadOutput
    from .outputs.wavelog import WavelogOutput
    from .outputs.qrz_upload import QrzUploadOutput
    from .outputs.hamqth_upload import HamqthUploadOutput
    from .outputs.hrdlog_upload import HrdlogUploadOutput
    from .outputs.eqsl_upload import EqslUploadOutput
    from .core.completer import NameQthCompleter
    from .utils.callsign_lookup import QrzXmlLookup

    hub.completer = None
    qrz = cfg.get("sources", {}).get("qrz_logbook", {})
    if qrz.get("complete_qsos") and qrz.get("username") and qrz.get("password"):
        hub.completer = NameQthCompleter(
            QrzXmlLookup(qrz["username"], qrz["password"], timeout=5.0))

    outputs = []
    out = cfg.get("outputs", {})
    missing = missing_output_settings(cfg)

    a = out.get("adif_file", {})
    if a.get("enabled", True):
        path = Path(a.get("path", "~/adif_hub_log.adi")).expanduser()
        o = AdifFileOutput(hub, path, manual=a.get("manual", False))
        hub.add_output(o.handle)
        outputs.append(o)

    u = out.get("udp_feed", {})
    if u.get("enabled", True):
        targets = [(t["host"], t["port"])
                   for t in u.get("targets", [{"host": "127.0.0.1", "port": 2238}])]
        o = UdpFeedOutput(hub, targets)
        hub.add_output(o.handle)
        outputs.append(o)

    ua = out.get("uaac", {})
    if ua.get("enabled", False):
        path = Path(ua.get("path", "~/adif_hub_uaac.adi")).expanduser()
        o = UaacOutput(hub, path, min_sources=ua.get("min_sources", 0),
                       manual=ua.get("manual", False))
        hub.add_output(o.handle)
        outputs.append(o)

    ltu = out.get("lotw_upload", {})
    if ltu.get("enabled", False):
        o = LotwUploadOutput(
            hub,
            station_location=ltu.get("station_location", "Home"),
            tqsl_path=ltu.get("tqsl_path", "tqsl"),
            batch_size=ltu.get("batch_size", 1),
            passphrase=ltu.get("passphrase", ""),
        )
        hub.add_output(o.handle)
        outputs.append(o)

    wl = out.get("wavelog", {})
    if wl.get("enabled", False):
        o = WavelogOutput(
            hub,
            base_url=wl.get("base_url", ""),
            api_key=wl.get("api_key", ""),
            station_profile_id=wl.get("station_profile_id", 1),
            verify_ssl=wl.get("verify_ssl", True),
            upload_delay=wl.get("upload_delay", 1.0),
        )
        hub.add_output(o.handle)
        outputs.append(o)

    qrzu = out.get("qrz_upload", {})
    if qrzu.get("enabled", False) and "qrz_upload" not in missing:
        o = QrzUploadOutput(hub, api_key=qrzu["api_key"])
        hub.add_output(o.handle)
        outputs.append(o)

    hqth = out.get("hamqth_upload", {})
    if hqth.get("enabled", False) and "hamqth_upload" not in missing:
        o = HamqthUploadOutput(
            hub,
            username=hqth["username"],
            password=hqth.get("password", ""),
            callsign=hqth.get("callsign", ""),
        )
        hub.add_output(o.handle)
        outputs.append(o)

    hrdlog = out.get("hrdlog_upload", {})
    if hrdlog.get("enabled", False) and "hrdlog_upload" not in missing:
        o = HrdlogUploadOutput(
            hub,
            callsign=hrdlog["callsign"],
            upload_code=hrdlog["upload_code"],
            upload_delay=hrdlog.get("upload_delay", 1.5),
        )
        hub.add_output(o.handle)
        outputs.append(o)

    eqslu = out.get("eqsl_upload", {})
    if eqslu.get("enabled", False) and "eqsl_upload" not in missing:
        # same account as for fetching the confirmations
        account = cfg.get("sources", {}).get("eqsl", {})
        o = EqslUploadOutput(
            hub,
            username=account["username"],
            password=account["password"],
            qth_nickname=eqslu.get("qth_nickname", ""),
        )
        hub.add_output(o.handle)
        outputs.append(o)

    return outputs


# Settings an upload output cannot work without: key → hint for the GUI
_REQUIRED_FIELDS: dict[str, tuple[tuple[str, str], ...]] = {
    "qrz_upload": (("api_key", "API-Key fehlt"),),
    "hamqth_upload": (("username", "Benutzername fehlt"),),
    "hrdlog_upload": (("callsign", "Rufzeichen fehlt"),
                      ("upload_code", "Upload-Code fehlt")),
}


def missing_output_settings(cfg: dict) -> dict[str, str]:
    """Enabled outputs that cannot be built: output_id → what is missing."""
    missing = {}
    for output_id, fields in _REQUIRED_FIELDS.items():
        section = cfg.get("outputs", {}).get(output_id, {})
        if not section.get("enabled", False):
            continue
        hints = [hint for key, hint in fields if not section.get(key)]
        if hints:
            missing[output_id] = hints[0]
    if cfg.get("outputs", {}).get("eqsl_upload", {}).get("enabled", False):
        account = cfg.get("sources", {}).get("eqsl", {})
        if not account.get("username"):
            missing["eqsl_upload"] = "Benutzername fehlt"
        elif not account.get("password"):
            missing["eqsl_upload"] = "Passwort fehlt"
    return missing


def build_sync_server(cfg: dict, hub) -> "PeerSyncServer | None":
    """Start the peer sync HTTP server if configured. Returns the server or None."""
    from .sync.peer import PeerSyncServer, load_or_create_key
    sync_cfg = cfg.get("sync", {})
    if not sync_cfg.get("server_enabled", False):
        return None
    key = load_or_create_key()
    port = sync_cfg.get("server_port", 7373)
    server = PeerSyncServer(hub, key=key, port=port)
    server.start()
    return server
