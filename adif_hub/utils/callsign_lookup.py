"""Callsign lookup via QRZ.com XML API, HamQTH XML API, and QRZ.ru HTML.

Only stdlib dependencies (urllib, xml.etree.ElementTree, html.parser, re).
"""

from __future__ import annotations

import logging
import re
import html as _html
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

log = logging.getLogger(__name__)

_QRZ_URL    = "https://xmldata.qrz.com/xml/current/"
_HAMQTH_URL = "https://www.hamqth.com/xml.php"
_QRZRU_URL       = "https://www.qrz.ru/db/{}"
_QRZRU_TRANS_URL = ("https://www-qrz-ru.translate.goog/db/{}"
                    "?_x_tr_sl=ru&_x_tr_tl={lang}&_x_tr_hl={lang}")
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
# Cyrillic → Latin transliteration (GOST 7.79-2000 System B / BGN-PCGN)
# ---------------------------------------------------------------------------

_CYR_MAP: dict[str, str] = {
    "А": "A",  "а": "a",
    "Б": "B",  "б": "b",
    "В": "V",  "в": "v",
    "Г": "G",  "г": "g",
    "Д": "D",  "д": "d",
    "Е": "E",  "е": "e",
    "Ё": "Yo", "ё": "yo",
    "Ж": "Zh", "ж": "zh",
    "З": "Z",  "з": "z",
    "И": "I",  "и": "i",
    "Й": "Y",  "й": "y",
    "К": "K",  "к": "k",
    "Л": "L",  "л": "l",
    "М": "M",  "м": "m",
    "Н": "N",  "н": "n",
    "О": "O",  "о": "o",
    "П": "P",  "п": "p",
    "Р": "R",  "р": "r",
    "С": "S",  "с": "s",
    "Т": "T",  "т": "t",
    "У": "U",  "у": "u",
    "Ф": "F",  "ф": "f",
    "Х": "Kh", "х": "kh",
    "Ц": "Ts", "ц": "ts",
    "Ч": "Ch", "ч": "ch",
    "Ш": "Sh", "ш": "sh",
    "Щ": "Shch", "щ": "shch",
    "Ъ": "",   "ъ": "",   # hard sign – omit
    "Ы": "Y",  "ы": "y",
    "Ь": "",   "ь": "",   # soft sign – omit
    "Э": "E",  "э": "e",
    "Ю": "Yu", "ю": "yu",
    "Я": "Ya", "я": "ya",
}


def _translit(text: str) -> str:
    """Transliterate Cyrillic characters to Latin (GOST 7.79 / BGN-PCGN).

    Non-Cyrillic characters are passed through unchanged.
    """
    return "".join(_CYR_MAP.get(ch, ch) for ch in text)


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
# Country (English) is also available from the flag image URL:
#   <img src="/images/flags/48/Russia.png" …>
#
# For translated output the Google Translate proxy is used
# (translate.goog), which renders the page server-side.
#
# Detailed fields (locator, CQ/ITU zone, etc.) require login and are
# therefore not available via this scraper.


class QrzRuScraper:
    """Callsign lookup via QRZ.ru public HTML pages.

    No account or credentials required.  Fetches via the Google Translate
    proxy so that city, region and country names arrive in the requested
    target language (default: ``"de"`` for German).

    Pass ``lang=None`` to fetch the original Russian page.
    """

    def __init__(self, timeout: float = 10.0, lang: str | None = "de") -> None:
        self.timeout = timeout
        self.lang = lang  # BCP-47 language tag, e.g. "de", "en", or None

    def _build_url(self, callsign: str) -> str:
        cs = urllib.parse.quote(callsign.upper())
        if self.lang:
            return _QRZRU_TRANS_URL.format(cs, lang=self.lang)
        return _QRZRU_URL.format(cs)

    def lookup(self, callsign: str) -> dict[str, str]:
        """Return a dict of QSO attr → value, or {} if not found.

        If a target language is configured, the Google Translate proxy is
        tried first.  On failure it falls back to the original Russian page.
        """
        if self.lang:
            try:
                result = self._fetch_and_parse(self._build_url(callsign), callsign)
                if result:
                    log.debug("QRZ.ru %s: translate.goog (%s) erfolgreich",
                              callsign, self.lang)
                    return result
                log.warning(
                    "QRZ.ru %s: translate.goog lieferte keine Daten — "
                    "Fallback auf russisches Original", callsign)
            except Exception as exc:
                log.warning(
                    "QRZ.ru %s: translate.goog Fehler (%s) — "
                    "Fallback auf russisches Original", callsign, exc)

        # Direct Russian page (also serves as fallback when translation fails)
        return self._fetch_and_parse(
            _QRZRU_URL.format(urllib.parse.quote(callsign.upper())), callsign)

    def _fetch_and_parse(self, url: str, callsign: str) -> dict[str, str]:
        accept = f"{self.lang},ru;q=0.8,en;q=0.5" if self.lang else "ru,en"
        req = urllib.request.Request(
            url, headers={"User-Agent": _BROWSER_UA, "Accept-Language": accept})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                body = resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                log.debug("QRZ.ru: %s nicht gefunden (%s)", callsign, url)
                return {}
            raise

        # A valid callsign page always contains the infoBlock div.
        # Search results / error pages don't.
        if 'id="infoBlock"' not in body and "id='infoBlock'" not in body:
            log.debug("QRZ.ru: %s — kein infoBlock (%s)", callsign, url)
            return {}

        return self._parse(body, callsign)

    def _parse(self, html: str, callsign: str) -> dict[str, str]:
        data: dict[str, str] = {}

        # ── Name ──────────────────────────────────────────────────────
        # First <b> inside the Verdana-font info div.
        # Names are proper nouns — Google Translate leaves them unchanged.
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

        # ── Country ───────────────────────────────────────────────────
        # Flag URL always carries the English name: /images/flags/48/Russia.png
        # <div style="float:right;…"><img …> <b>Russland / Россия</b>
        m_flag = re.search(r"/images/flags/\d+/([^.\"']+)\.png", html)
        m_ctry = re.search(
            r"float\s*:\s*right[^>]*>.*?<b>(.*?)</b>",
            html, re.DOTALL | re.IGNORECASE)
        country_local = re.sub(r"\s+", " ", m_ctry.group(1)).strip() if m_ctry else ""

        if m_flag:
            flag_country = m_flag.group(1)   # e.g. "Russia" (always English)
            # Prefer the translated name from the page (<b>Russland</b>)
            # when it doesn't contain Cyrillic — otherwise use the flag URL.
            if country_local and not any(ch in _CYR_MAP for ch in country_local):
                data["country"] = country_local  # translated: "Russland"
            else:
                data["country"] = flag_country   # fallback: "Russia"
        elif country_local:
            data["country"] = country_local

        # ── QTH / Region ──────────────────────────────────────────────
        # Text node after </b><br> in the Verdana div.
        # Translated:  "Balashikha,  Oblast Moskau  Russland"
        # Original:    "Балашиха,    Московская обл.    Россия"
        m = re.search(
            r"font-family\s*:\s*Verdana[^\"']*[\"'][^>]*>.*?</b>\s*<br[^>]*>\s*(.*?)\s*<br",
            html, re.DOTALL | re.IGNORECASE)
        if m:
            loc = re.sub(r"\s+", " ", m.group(1)).strip()
            # Strip country name from the end (whatever language it's in)
            if country_local and loc.endswith(country_local):
                loc = loc[: -len(country_local)].strip()
            if "," in loc:
                city, region = loc.split(",", 1)
                data["qth"] = city.strip()
                region = region.strip()
                if region:
                    data["state"] = region
            elif loc:
                data["qth"] = loc

        # ── Transliterate any remaining Cyrillic ──────────────────────
        # translate.goog sometimes encodes untranslated text as HTML entities
        # (&#1042;&#1083;… instead of UTF-8).  Unescape first, then check for
        # Cyrillic and apply GOST transliteration.
        for key in ("name", "qth", "state", "country"):
            val = data.get(key, "")
            if not val:
                continue
            val = _html.unescape(val)   # resolve &#xxxx; → real Unicode
            if any(ch in _CYR_MAP for ch in val):
                val = _translit(val)
            data[key] = val

        log.debug("QRZ.ru %s: %d Felder: %s", callsign, len(data), list(data))
        return data
