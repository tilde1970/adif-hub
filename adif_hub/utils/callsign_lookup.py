"""Callsign lookup via QRZ.com XML API, HamQTH XML API, and QRZ.ru HTML.

Only stdlib dependencies (urllib, xml.etree.ElementTree, html.parser, re).
"""

from __future__ import annotations

import logging
import re
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

log = logging.getLogger(__name__)

_QRZ_URL    = "https://xmldata.qrz.com/xml/current/"
_HAMQTH_URL = "https://www.hamqth.com/xml.php"
_QRZRU_URL  = "https://www.qrz.ru/db/{}"
_AGENT      = "ADIF-Hub"
_BROWSER_UA = ("Mozilla/5.0 (X11; Linux x86_64; rv:124.0) "
               "Gecko/20100101 Firefox/124.0")


def _find_local(parent: ET.Element, local_name: str) -> ET.Element | None:
    """Find first direct child whose local tag name matches, ignoring namespace."""
    for child in parent:
        tag = child.tag.split("}", 1)[-1] if "}" in child.tag else child.tag
        if tag == local_name:
            return child
    return None


def _text_local(parent: ET.Element, local_name: str) -> str:
    """Get text of first direct child with matching local tag name."""
    el = _find_local(parent, local_name)
    return (el.text or "").strip() if el is not None else ""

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
        session = _find_local(root, "Session")
        if session is None:
            raise RuntimeError("QRZ.com: Keine Session in Antwort")
        error = _text_local(session, "Error")
        if error:
            raise PermissionError(f"QRZ.com Anmeldung: {error}")
        key = _text_local(session, "Key")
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

        session = _find_local(root, "Session")
        error = _text_local(session, "Error") if session is not None else None
        if error:
            if "timeout" in error.lower() and retry:
                log.debug("QRZ.com: Session abgelaufen — erneuere")
                self._session = self._get_session()
                return self._do_lookup(callsign, retry=False)
            log.debug("QRZ.com lookup %s: %s", callsign, error)
            return {}

        cs = _find_local(root, "Callsign")
        if cs is None:
            return {}

        data: dict[str, str] = {}
        # Combine first name + last name
        fname = _text_local(cs, "fname")
        lname = _text_local(cs, "name")
        full  = " ".join(p for p in [fname, lname] if p).strip()
        if full:
            data["name"] = full

        for xml_field, qso_attr in _QRZ_MAP.items():
            if qso_attr is None:
                continue
            val = _text_local(cs, xml_field)
            if val:
                data[qso_attr] = val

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


# ---------------------------------------------------------------------------
# QRZ.ru — public HTML scraper (no credentials required)
# ---------------------------------------------------------------------------
#
# Without login QRZ.ru shows only basic data inside a styled <div>:
#
#   <div style="font-family:Verdana,...">
#       <b>Владимир Полянский</b>
#       <br>
#       Балашиха,    Московская обл.    Россия<br>
#       …
#   </div>
#
# Country (English) is available from the flag image URL:
#   <img src="/images/flags/48/Russia.png" …>
#
# Detailed fields (locator, CQ/ITU zone, etc.) require login and are
# therefore not available via this scraper.


class QrzRuScraper:
    """Callsign lookup via QRZ.ru public HTML pages.

    No account or credentials required. Extracts name, QTH, region, and
    country from ``https://www.qrz.ru/db/<CALLSIGN>``.
    """

    def __init__(self, timeout: float = 10.0) -> None:
        self.timeout = timeout

    def lookup(self, callsign: str) -> dict[str, str]:
        """Return a dict of QSO attr → value, or {} if not found."""
        url = _QRZRU_URL.format(urllib.parse.quote(callsign.upper()))
        req = urllib.request.Request(
            url, headers={"User-Agent": _BROWSER_UA, "Accept-Language": "ru,en"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                body = resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                log.debug("QRZ.ru: %s nicht gefunden", callsign)
                return {}
            raise

        # A valid callsign page always contains the infoBlock div.
        # Search results / error pages don't.
        if 'id="infoBlock"' not in body and "id='infoBlock'" not in body:
            log.debug("QRZ.ru: %s — kein infoBlock, Rufzeichen nicht gefunden",
                      callsign)
            return {}

        return self._parse(body, callsign)

    def _parse(self, html: str, callsign: str) -> dict[str, str]:
        data: dict[str, str] = {}

        # ── Name ──────────────────────────────────────────────────────
        # Primary: first <b> inside the Verdana-font info div
        #   <div style="font-family:Verdana,..."><b>Имя Фамилия</b>
        m = re.search(
            r'font-family\s*:\s*Verdana[^"\']*["\'][^>]*>\s*<b>(.*?)</b>',
            html, re.DOTALL | re.IGNORECASE)
        if m:
            name = re.sub(r"\s+", " ", m.group(1)).strip()
            if name:
                data["name"] = name

        # Fallback: page title "R3HX - Владимир Полянский :: …"
        if "name" not in data:
            m = re.search(
                r"<title>\s*\S+\s*-\s*(.*?)\s*::", html, re.IGNORECASE)
            if m:
                name = re.sub(r"\s+", " ", m.group(1)).strip()
                if name:
                    data["name"] = name

        # ── Country (English) ─────────────────────────────────────────
        # /images/flags/48/Russia.png  →  "Russia"
        m = re.search(r"/images/flags/\d+/([^.\"']+)\.png", html)
        if m:
            data["country"] = m.group(1)

        # Russian country name used to strip it from the location line
        # <div style="float:right;…"><img …> <b>Россия</b>
        m = re.search(
            r"float\s*:\s*right[^>]*>.*?<b>(.*?)</b>",
            html, re.DOTALL | re.IGNORECASE)
        country_ru = re.sub(r"\s+", " ", m.group(1)).strip() if m else ""

        # ── QTH / Region ──────────────────────────────────────────────
        # Text node after </b><br> in the Verdana div:
        #   "Балашиха,    Московская обл.    Россия"
        m = re.search(
            r"font-family\s*:\s*Verdana[^\"']*[\"'][^>]*>.*?</b>\s*<br[^>]*>\s*(.*?)\s*<br",
            html, re.DOTALL | re.IGNORECASE)
        if m:
            loc = re.sub(r"\s+", " ", m.group(1)).strip()
            # Strip Russian country name from the end
            if country_ru and loc.endswith(country_ru):
                loc = loc[: -len(country_ru)].strip()
            if "," in loc:
                city, region = loc.split(",", 1)
                data["qth"] = city.strip()
                region = region.strip()
                if region:
                    data["state"] = region
            elif loc:
                data["qth"] = loc

        log.debug("QRZ.ru %s: %d Felder: %s", callsign, len(data), list(data))
        return data
