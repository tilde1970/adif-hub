"""Callsign lookup via QRZ.com XML API and HamQTH XML API.

Both classes cache the session key and refresh it automatically on timeout.
Only stdlib dependencies (urllib, xml.etree.ElementTree).
"""

from __future__ import annotations

import logging
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

log = logging.getLogger(__name__)

_QRZ_URL    = "https://xmldata.qrz.com/xml/current/"
_HAMQTH_URL = "https://www.hamqth.com/xml.php"
_NS_QRZ     = "urn:xmethods-qrz-com"
_AGENT      = "ADIF-Hub"

# QRZ.com XML element → QSO attribute name
# fname + name are combined into qso.name (handled separately)
_QRZ_MAP: dict[str, str | None] = {
    "fname":   None,       # combined with "name" → qso.name
    "name":    None,       # see above
    "addr2":   "qth",      # city / QTH
    "state":   "state",
    "country": "country",
    "dxcc":    "dxcc",
    "cqzone":  "cqz",
    "ituzone": "ituz",
    "grid":    "gridsquare",
    "county":  "cnty",
    "cont":    "cont",
    "iota":    "iota",
    "lat":     "lat",
    "lon":     "lon",
    "email":   "email",
    "url":     "web",
}

# HamQTH XML element → QSO attribute name
_HAMQTH_MAP: dict[str, str] = {
    "nick":      "name",
    "qth":       "qth",
    "country":   "country",
    "adif":      "dxcc",
    "cq":        "cqz",
    "itu":       "ituz",
    "grid":      "gridsquare",
    "adr_state": "state",
    "continent": "cont",
    "iota":      "iota",
    "latitude":  "lat",
    "longitude": "lon",
    "email":     "email",
    "web":       "web",
}


class QrzXmlLookup:
    """Callsign data lookup via QRZ.com XML subscription API.

    Requires a QRZ.com account with XML data access (subscription).
    Uses username + password, NOT the logbook API key.
    """

    def __init__(self, username: str, password: str,
                 timeout: float = 10.0) -> None:
        self.username = username
        self.password = password
        self.timeout = timeout
        self._session: str | None = None

    def _get_session(self) -> str:
        params = urllib.parse.urlencode({
            "username": self.username,
            "password": self.password,
            "agent":    _AGENT,
        })
        with urllib.request.urlopen(
                f"{_QRZ_URL}?{params}", timeout=self.timeout) as resp:
            body = resp.read().decode("latin-1", errors="replace")
        root = ET.fromstring(body)
        ns = {"q": _NS_QRZ}
        session = root.find("q:Session", ns)
        if session is None:
            raise RuntimeError("QRZ.com: Keine Session in Antwort")
        error = session.findtext("q:Error", namespaces=ns)
        if error:
            raise PermissionError(f"QRZ.com Anmeldung: {error}")
        key = session.findtext("q:Key", namespaces=ns)
        if not key:
            raise RuntimeError("QRZ.com: Kein Session-Key empfangen")
        log.debug("QRZ.com: neue Session erhalten")
        return key

    def lookup(self, callsign: str) -> dict[str, str]:
        """Look up a callsign. Returns dict of QSO attr → value.

        Returns an empty dict if the callsign is not found.
        Raises on auth/network errors.
        """
        if not self._session:
            self._session = self._get_session()
        return self._do_lookup(callsign, retry=True)

    def _do_lookup(self, callsign: str, retry: bool) -> dict[str, str]:
        params = urllib.parse.urlencode({
            "s":        self._session,
            "callsign": callsign,
        })
        with urllib.request.urlopen(
                f"{_QRZ_URL}?{params}", timeout=self.timeout) as resp:
            body = resp.read().decode("latin-1", errors="replace")
        root = ET.fromstring(body)
        ns = {"q": _NS_QRZ}

        session = root.find("q:Session", ns)
        error = session.findtext("q:Error", namespaces=ns) if session else None
        if error:
            if "timeout" in error.lower() and retry:
                log.debug("QRZ.com: Session abgelaufen — erneuere")
                self._session = self._get_session()
                return self._do_lookup(callsign, retry=False)
            log.debug("QRZ.com lookup %s: %s", callsign, error)
            return {}

        cs = root.find("q:Callsign", ns)
        if cs is None:
            return {}

        data: dict[str, str] = {}
        # Combine first name + last name
        fname = cs.findtext("q:fname", namespaces=ns) or ""
        lname = cs.findtext("q:name",  namespaces=ns) or ""
        full  = " ".join(p for p in [fname, lname] if p).strip()
        if full:
            data["name"] = full

        for xml_field, qso_attr in _QRZ_MAP.items():
            if qso_attr is None:
                continue
            val = cs.findtext(f"q:{xml_field}", namespaces=ns)
            if val and val.strip():
                data[qso_attr] = val.strip()

        log.debug("QRZ.com %s: %d Felder gefunden", callsign, len(data))
        return data


class HamqthXmlLookup:
    """Callsign data lookup via HamQTH.com XML API.

    Uses the same username + password as the HamQTH upload output.
    """

    def __init__(self, username: str, password: str,
                 timeout: float = 10.0) -> None:
        self.username = username
        self.password = password
        self.timeout = timeout
        self._session: str | None = None

    def _get_session(self) -> str:
        params = urllib.parse.urlencode({
            "u": self.username,
            "p": self.password,
        })
        with urllib.request.urlopen(
                f"{_HAMQTH_URL}?{params}", timeout=self.timeout) as resp:
            body = resp.read().decode("utf-8", errors="replace")
        root = ET.fromstring(body)
        session = self._find(root, "session")
        if session is None:
            raise RuntimeError("HamQTH: Keine Session in Antwort")
        error = self._text(session, "error")
        if error:
            raise PermissionError(f"HamQTH Anmeldung: {error}")
        key = self._text(session, "session_id")
        if not key:
            raise RuntimeError("HamQTH: Kein Session-Key empfangen")
        log.debug("HamQTH: neue Session erhalten")
        return key

    @staticmethod
    def _find(parent: ET.Element, tag: str) -> ET.Element | None:
        """Find a child element with or without the HamQTH namespace."""
        return (parent.find(tag) or
                parent.find(f"{{https://www.hamqth.com}}{tag}"))

    @staticmethod
    def _text(parent: ET.Element, tag: str) -> str:
        """Get text of a child element with or without namespace."""
        el = (parent.find(tag) or
              parent.find(f"{{https://www.hamqth.com}}{tag}"))
        return (el.text or "").strip() if el is not None else ""

    def lookup(self, callsign: str) -> dict[str, str]:
        """Look up a callsign. Returns dict of QSO attr → value."""
        if not self._session:
            self._session = self._get_session()
        return self._do_lookup(callsign, retry=True)

    def _do_lookup(self, callsign: str, retry: bool) -> dict[str, str]:
        params = urllib.parse.urlencode({
            "id":       self._session,
            "callsign": callsign,
            "prg":      _AGENT,
        })
        with urllib.request.urlopen(
                f"{_HAMQTH_URL}?{params}", timeout=self.timeout) as resp:
            body = resp.read().decode("utf-8", errors="replace")
        root = ET.fromstring(body)

        session = self._find(root, "session")
        if session is not None:
            error = self._text(session, "error")
            if error:
                if ("session" in error.lower() or
                        "timeout" in error.lower()) and retry:
                    log.debug("HamQTH: Session abgelaufen — erneuere")
                    self._session = self._get_session()
                    return self._do_lookup(callsign, retry=False)
                log.debug("HamQTH lookup %s: %s", callsign, error)
                return {}

        search = self._find(root, "search")
        if search is None:
            return {}

        data: dict[str, str] = {}
        for xml_field, qso_attr in _HAMQTH_MAP.items():
            val = self._text(search, xml_field)
            if val:
                data[qso_attr] = val

        log.debug("HamQTH %s: %d Felder gefunden", callsign, len(data))
        return data
