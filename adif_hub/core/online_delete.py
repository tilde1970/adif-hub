"""Delete QSOs at the online services, as far as their APIs allow it.

Two steps, because deleting online cannot be undone: ``plan()`` looks up what
each service has, the user picks from that, ``execute()`` deletes it.

* QRZ.com, Wavelog, HamQTH — the QSO is looked up first.
* HRDLog — no lookup available; the delete request is simply sent.
* LoTW, eQSL, Club Log — not supported here; reported for manual action.
"""

from __future__ import annotations

import copy
import json
import logging
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from ..outputs.base import PendingUploads
from .adif_parser import AdifParser, AdifWriter
from .hub import _normalize_mode
from .adif_modes import tracking_mode
from .qso import QSO
from .merge_rules import _GENERIC_MODES, _mode_key, _qso_to_row, _separate_contacts
from .wavelog_v2 import WavelogV2

log = logging.getLogger(__name__)

_USER_AGENT = "ADIF-Hub"
_QRZ_URL = "https://logbook.qrz.com/api"
_HAMQTH_URL = "https://www.hamqth.com/api/v2/"
_HRDLOG_URL = "https://robot.hrdlog.net/NewEntry.aspx"
_WINDOW_S = 120
_TIMEOUT = 30


class NotFound(Exception):
    """The service has no such QSO."""


@dataclass
class Item:
    """One thing to delete (or to report) for one QSO at one service."""
    qso: QSO
    service: str
    state: str                 # found | shared | unchecked | manual | error
    text: str = ""             # what was found, or why not
    ref: object = None         # service specific key for delete()
    other: QSO | None = None   # the record at the service


def _open(request: urllib.request.Request, **kwargs) -> bytes:
    with urllib.request.urlopen(request, timeout=_TIMEOUT, **kwargs) as resp:
        return resp.read()


def _describe(call, when: datetime, band, mode) -> str:
    return f"{call} {when:%d.%m.%Y %H:%M} {band} {mode}"


def _same_contact(qso: QSO, other: QSO) -> bool:
    """Strict match: never delete a contact that merely looks similar."""
    if not (qso.qso_date and qso.time_on and other.qso_date and other.time_on):
        return False
    _normalize_mode(other)
    mine, theirs = _mode_key(qso.mode), _mode_key(other.mode)
    apart = abs(datetime.combine(qso.qso_date, qso.time_on)
                - datetime.combine(other.qso_date, other.time_on))
    return (other.call.upper() == qso.call.upper()
            and (other.band or "").lower() == (qso.band or "").lower()
            and (mine == theirs or theirs in _GENERIC_MODES)
            and apart.total_seconds() <= _WINDOW_S
            and not _separate_contacts(_qso_to_row(qso), _qso_to_row(other)))


class Qrz:
    name = "QRZ.com"
    blind = False

    def __init__(self, api_key: str) -> None:
        self._key = api_key
        self._cache: dict[str, list[QSO]] = {}

    def _call(self, **params) -> dict[str, str]:
        from ..sources.qrz_logbook import _parse_response
        request = urllib.request.Request(
            _QRZ_URL, data=urllib.parse.urlencode({"KEY": self._key, **params}).encode(),
            method="POST", headers={"User-Agent": _USER_AGENT})
        raw = _open(request)
        try:
            body = raw.decode("utf-8")
        except UnicodeDecodeError:
            body = raw.decode("latin-1")
        return _parse_response(body)

    def _list(self, call: str) -> list[QSO]:
        if call not in self._cache:
            result = self._call(ACTION="FETCH", OPTION=f"TYPE:ADIF,CALL:{call}")
            status = result.get("RESULT", "").upper()
            reason = result.get("REASON", "")
            empty = (result.get("COUNT") == "0"
                     and (not reason or "no record" in reason.lower()
                          or "no match" in reason.lower()))
            if status != "OK" and not empty:
                raise RuntimeError(reason or f"Antwort: {status or 'nicht lesbar'}")
            self._cache[call] = list(AdifParser.stream_string(result.get("ADIF", "")))
        return self._cache[call]

    def find(self, qso: QSO) -> list[Item]:
        items = []
        for other in self._list(qso.call.upper()):
            logid = other.extra.get("app_qrzlog_logid", "")
            if logid.isdigit() and _same_contact(qso, other):
                when = datetime.combine(other.qso_date, other.time_on)
                items.append(Item(qso, self.name, "found", _describe(
                    other.call, when, other.band, other.mode), logid, other))
        return items

    def delete(self, item: Item) -> None:
        result = self._call(ACTION="DELETE", LOGIDS=item.ref)
        if result.get("RESULT", "").upper() != "OK":
            raise RuntimeError(result.get("REASON") or f"Antwort: {result.get('RESULT')}")


class Wavelog:
    name = "Wavelog"
    blind = False

    def __init__(self, client: WavelogV2) -> None:
        self._client = client
        self._cache: dict[str, list[dict]] = {}

    def find(self, qso: QSO) -> list[Item]:
        call = qso.call.upper()
        if call not in self._cache:
            self._cache[call] = self._client.list_qsos(callsign=call)
        items = []
        for row in self._cache[call]:
            when = datetime.fromisoformat(row["qso_date"]).replace(tzinfo=None)
            other = QSO(call=row["call"], band=row.get("band") or "",
                        mode=row.get("mode") or "", submode=row.get("submode") or "",
                        qso_date=when.date(), time_on=when.time(),
                        station_callsign=row.get("station_callsign") or "")
            if _same_contact(qso, other):
                items.append(Item(qso, self.name, "found", _describe(
                    other.call, when, other.band, other.mode), row["id"], other))
        return items

    def delete(self, item: Item) -> None:
        self._client.delete(item.ref)


class HamQth:
    name = "HamQTH"
    # cannot tell apart two entries of the same minute
    blind = True

    def __init__(self, username: str, password: str, callsign: str = "") -> None:
        self._user, self._password = username, password
        self._callsign = (callsign or username).upper()
        self._token = ""

    def find(self, qso: QSO) -> list[Item]:
        if (qso.station_callsign or self._callsign).upper() != self._callsign:
            return []      # another station callsign has a log of its own
        params = {"mycall": qso.call, "hiscall": self._callsign,
                  "date": qso.qso_date.isoformat(), "band": qso.band.upper()}
        request = urllib.request.Request(
            _HAMQTH_URL + "verify?" + urllib.parse.urlencode(params),
            headers={"User-Agent": _USER_AGENT})
        answer = json.loads(_open(request))
        time.sleep(1.0)    # the service is free
        if not answer.get("log"):
            raise RuntimeError(f"Kein HamQTH-Log für {self._callsign}")
        if not answer.get("found"):
            return []
        when = datetime.combine(qso.qso_date, qso.time_on)
        return [Item(qso, self.name, "found",
                     f"am {when:%d.%m.%Y} auf {qso.band} vorhanden "
                     "(Uhrzeit und Mode nicht geprüft)")]

    def _login(self) -> str:
        if not self._token:
            request = urllib.request.Request(
                _HAMQTH_URL + "login", method="POST",
                data=json.dumps({"callsign": self._user,
                                 "password": self._password}).encode(),
                headers={"Content-Type": "application/json", "User-Agent": _USER_AGENT})
            self._token = json.loads(_open(request))["token"]
        return self._token

    def delete(self, item: Item) -> None:
        qso = item.qso
        params = {"call": qso.call, "qso_date": qso.qso_date.strftime("%Y%m%d"),
                  "time_on": qso.time_on.strftime("%H%M"), "band": qso.band.upper(),
                  "mode": tracking_mode(qso.mode).upper()}
        if self._callsign != self._user.upper():
            params["callsign"] = self._callsign
        request = urllib.request.Request(
            _HAMQTH_URL + "log/qso?" + urllib.parse.urlencode(params), method="DELETE",
            headers={"Authorization": f"Bearer {self._login()}",
                     "User-Agent": _USER_AGENT})
        try:
            _open(request)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                # it was there on that day, but time or mode differ
                raise RuntimeError(
                    "Uhrzeit oder Mode weichen ab, bitte auf HamQTH löschen") from exc
            raise


class HrdLog:
    name = "HRDLog"
    # cannot tell apart two entries of the same minute
    blind = True

    def __init__(self, callsign: str, upload_code: str) -> None:
        self._callsign, self._code = callsign.upper(), upload_code

    def find(self, qso: QSO) -> list[Item]:
        if (qso.station_callsign or self._callsign).upper() != self._callsign:
            return []
        return [Item(qso, self.name, "unchecked",
                     "keine Suche möglich, Löschauftrag wird gesendet")]

    def delete(self, item: Item) -> None:
        qso = item.qso
        key = QSO(call=qso.call, qso_date=qso.qso_date, time_on=qso.time_on,
                  band=qso.band, mode=qso.mode)
        request = urllib.request.Request(
            _HRDLOG_URL, method="POST", headers={"User-Agent": _USER_AGENT},
            data=urllib.parse.urlencode({
                "Callsign": self._callsign, "Code": self._code, "App": _USER_AGENT,
                "Cmd": "DELETE", "ADIFKey": AdifWriter.record(key).strip()}).encode())
        values = {el.tag.rsplit("}", 1)[-1]: (el.text or "").strip()
                  for el in ET.fromstring(_open(request)).iter()}
        if "error" in values or "delete" not in values:
            raise RuntimeError(values.get("error") or "Antwort nicht lesbar")
        if values["delete"] == "0":
            raise NotFound


def services_from_config(cfg: dict) -> list:
    """All services with credentials, whether or not they are switched on."""
    sources, outputs = cfg.get("sources", {}), cfg.get("outputs", {})
    services: list = []

    key = (sources.get("qrz_logbook", {}).get("api_key")
           or outputs.get("qrz_upload", {}).get("api_key"))
    if key:
        services.append(Qrz(key))

    wl = outputs.get("wavelog", {})
    if wl.get("base_url") and wl.get("v2_token"):
        services.append(Wavelog(WavelogV2(
            wl["base_url"], wl["v2_token"], wl.get("verify_ssl", True))))

    hq = outputs.get("hamqth_upload", {})
    if hq.get("username") and hq.get("password"):
        services.append(HamQth(hq["username"], hq["password"], hq.get("callsign", "")))

    hrd = outputs.get("hrdlog_upload", {})
    if hrd.get("callsign") and hrd.get("upload_code"):
        services.append(HrdLog(hrd["callsign"], hrd["upload_code"]))

    return services


def _manual(qso: QSO, services: list) -> list[Item]:
    """Services that have the QSO but cannot be handled from here."""
    sources = {s.lower() for s in (qso._source or "").split("+")}
    items = []
    if "lotw" in sources or qso.lotw_qsl_sent == "Y" or qso.lotw_qsl_rcvd == "Y":
        items.append(Item(qso, "LoTW", "manual", "LoTW kann nichts löschen"))
    if "eqsl" in sources or qso.eqsl_qsl_sent == "Y":
        items.append(Item(qso, "eQSL", "manual", "bitte auf eQSL.cc löschen"))
    if str(qso.extra.get("clublog_qso_upload_status", "")).upper() == "Y" or \
            getattr(qso, "clublog_qso_upload_status", "") == "Y":
        items.append(Item(qso, "Club Log", "manual", "bitte auf Club Log löschen"))
    if "wavelog" in sources and not any(s.name == "Wavelog" for s in services):
        items.append(Item(qso, "Wavelog", "manual", "kein v2-Token konfiguriert"))
    return items


def _has_twin(qso: QSO, others: list[QSO]) -> bool:
    """Another record of the same call at the same time, e.g. with a wrong mode."""
    if not (qso.qso_date and qso.time_on):
        return False
    mine = datetime.combine(qso.qso_date, qso.time_on)
    return any(
        o.call.upper() == qso.call.upper() and o.qso_date and o.time_on
        and abs(datetime.combine(o.qso_date, o.time_on)
                - mine).total_seconds() <= _WINDOW_S
        for o in others)


def _apart(a: QSO, b: QSO) -> float:
    return abs((datetime.combine(a.qso_date, a.time_on)
                - datetime.combine(b.qso_date, b.time_on)).total_seconds())


def _protect(items: list[Item], kept: list[QSO]) -> list[Item]:
    """Don't pre-select online records that belong to a QSO that stays."""
    for item in items:
        if item.other is not None and any(
                _same_contact(k, item.other)
                and _apart(k, item.other) <= _apart(item.qso, item.other)
                for k in kept):
            item.state = "shared"
            item.text += " – gehört auch zu einem QSO, das bleibt"
    return items


def friendly(exc: Exception) -> str:
    """An error message a user can act on."""
    text = str(exc)
    code = getattr(exc, "code", None)
    match = re.search(r"Wavelog HTTP (\d{3})", text)
    if match:
        code = int(match[1])
    if code == 401:
        return "Anmeldung abgelehnt, bitte Zugangsdaten prüfen"
    if code == 403:
        return ("Keine Berechtigung (das Wavelog-Token braucht qso:delete)"
                if match else "Keine Berechtigung, bitte Zugangsdaten prüfen")
    if isinstance(code, int):
        return f"Der Dienst meldet Fehler {code}"
    if isinstance(exc, urllib.error.URLError) or isinstance(exc, TimeoutError):
        return "Keine Verbindung zum Dienst"
    return text


def plan(services: list, qsos: list[QSO], progress=None,
         kept: list[QSO] | None = None, cancelled=lambda: False) -> list[Item]:
    """Look up every QSO at every service.  *kept*: the records that stay."""
    items: list[Item] = []
    failures = {s.name: 0 for s in services}
    for number, qso in enumerate(qsos, 1):
        if cancelled():
            break
        items += _manual(qso, services)
        for service in services:
            if not (qso.qso_date and qso.time_on and qso.band):
                items.append(Item(qso, service.name, "error",
                                  "Datum, Zeit oder Band fehlt"))
                continue
            if failures[service.name] >= 3:     # wrong key, server down
                items.append(Item(qso, service.name, "error", "nicht abgefragt"))
                continue
            if service.blind and _has_twin(qso, kept or []):
                items.append(Item(
                    qso, service.name, "manual",
                    "zweiter Eintrag zur selben Zeit, bitte dort von Hand prüfen"))
                continue
            try:
                items += _protect(service.find(qso), kept or [])
                failures[service.name] = 0
            except Exception as exc:
                log.warning("%s: Suche nach %s fehlgeschlagen: %s",
                            service.name, qso.call, exc)
                failures[service.name] += 1
                items.append(Item(qso, service.name, "error", friendly(exc)))
        if progress:
            progress(number, len(qsos))
    return items


SOURCE_FIELD = "app_adifhub_source"
ROW_FIELD = "app_adifhub_row"


def save_copy(qsos: list[QSO], folder: Path, changed: bool = False) -> Path:
    """Keep the records as ADIF before they are gone everywhere.

    *changed*: they are about to be edited or merged; remember their rows so
    that exactly this state can be written back.
    """
    folder.mkdir(parents=True, exist_ok=True)
    prefix = "geaendert" if changed else "geloescht"
    path = folder / f"{prefix}_{datetime.now():%Y%m%d_%H%M%S_%f}.adi"
    records = []
    for qso in qsos:
        kept = copy.copy(qso)     # which programs and services had it
        kept.extra = {**qso.extra, SOURCE_FIELD: qso._source}
        if changed and qso._db_id is not None:
            kept.extra[ROW_FIELD] = str(qso._db_id)
        records.append(AdifWriter.record(kept))
    path.write_text(AdifWriter.header() + "".join(records), encoding="utf-8")
    return path


def execute(services: list, items: list[Item],
            progress=None) -> tuple[int, list[tuple[Item, str]]]:
    """Delete the given items.  Returns (number deleted, [(item, error)])."""
    by_name = {s.name: s for s in services}
    done, errors = 0, []
    for number, item in enumerate(items, 1):
        try:
            by_name[item.service].delete(item)
            done += 1
            log.info("%s: gelöscht: %s", item.service, item.qso)
        except NotFound:
            log.info("%s: nicht vorhanden: %s", item.service, item.qso)
        except Exception as exc:
            log.warning("%s: %s nicht gelöscht: %s", item.service, item.qso, exc)
            errors.append((item, friendly(exc)))
        if progress:
            progress(number, len(items))
    return done, errors


def drop_pending(store_dir: Path, qsos: list[QSO]) -> None:
    """Forget queued uploads, or they would put deleted QSOs back online."""
    path = store_dir / "pending_uploads.db"
    if path.exists():
        pending = PendingUploads(path)
        for qso in qsos:
            pending.discard(qso)
