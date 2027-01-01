"""Search expressions for the QSO table.

Terms are combined with AND:

    krefeld               in any field (but not one's own station data)
    band:40m              in one field
    land:=niger           the whole field, not Nigeria
    -ft8   -quelle:lotw   not
    "bad bentheim"        exactly this text
    datum:2026-12         a year, month or day
    datum:2026-01..2026-06-30   a period, either end may be left open
"""

from __future__ import annotations

import re
from dataclasses import dataclass, fields
from datetime import date, time

from .qso import QSO

# What people type → ADIF field; any ADIF field name works as well
ALIASES = {
    "call": "call", "rufzeichen": "call", "band": "band", "mode": "mode",
    "grid": "gridsquare", "locator": "gridsquare", "name": "name", "qth": "qth",
    "land": "country", "country": "country", "freq": "freq", "frequenz": "freq",
    "kommentar": "comment", "comment": "comment", "cq": "cqz", "itu": "ituz",
    "dxcc": "dxcc", "pota": "pota_ref", "sota": "sota_ref", "wwff": "wwff_ref",
    "iota": "iota", "datum": "datum", "date": "datum", "quelle": "quelle",
    "source": "quelle",
}
_EXACT = {"band", "dxcc", "cqz", "ituz"}     # "20m" is not "120m"

_FIELDS = tuple(f.name for f in fields(QSO) if not f.name.startswith("_")
                and f.name != "extra")
# Nearly every record carries these: "dl" or "jo41" would match everything.
_OWN = {"station_callsign", "operator", "owner_callsign"}

# A leading "-" negates, but "-12" is a signal report.
_TOKEN = re.compile(r'-?(?:\w+:=?)?"[^"]*"?|\S+')


@dataclass(frozen=True)
class Term:
    field: str      # "" = any field
    value: str      # lower case
    negated: bool = False
    exact: bool = False     # "field:=value"


def tokens(text: str) -> list[str]:
    return _TOKEN.findall(text)


def parse_token(token: str) -> Term | None:
    negated = len(token) > 1 and token[0] == "-" and not token[1].isdigit()
    if negated:
        token = token[1:]
    field = ""
    name, colon, value = token.partition(":")
    if colon and not name.startswith('"'):
        key = name.lower()
        field = ALIASES.get(key) or (key if key in _FIELDS else "")
        if field:
            token = value
    exact = bool(field) and token.startswith("=")
    if exact:
        token = token[1:]
    token = token.strip('"').lower()
    if not field and re.fullmatch(r"\d{1,2}\.\d{1,2}\.\d{4}", token):
        field = "datum"         # a German date needs no field name
    if field == "datum":
        token = "..".join(map(_iso, token.split("..")))
    return Term(field, token, negated, exact) if token else None


_ISO = re.compile(r"\d{4}(-\d\d){0,2}")
_UNKNOWN = re.compile(r"-?([A-Za-z_]{2,}):(?!//)")


def _iso(text: str) -> str:
    """"31.12.2026" and "12.2026" as ISO dates; anything else unchanged."""
    match = re.fullmatch(r"(?:(\d{1,2})\.)?(\d{1,2})\.(\d{4})", text)
    if not match:
        return text
    day, month, year = match.groups()
    return f"{year}-{int(month):02d}" + (f"-{int(day):02d}" if day else "")


def _is_date(text: str) -> bool:
    """A year, month or day that exists."""
    if not _ISO.fullmatch(text):
        return False
    parts = [int(p) for p in text.split("-")] + [1, 1]
    try:
        date(*parts[:3])
    except ValueError:
        return False
    return True


def problems(text: str) -> list[str]:
    """Why a search may find nothing although the QSOs exist."""
    found = []
    for token in tokens(text):
        term = parse_token(token)
        if term is None:
            continue
        unknown = _UNKNOWN.match(token)
        if not term.field and unknown:
            found.append(f"Unbekanntes Feld „{unknown[1]}“")
        elif term.field == "datum":
            start, dots, end = term.value.partition("..")
            if any(b and not _is_date(b) for b in (start, end)):
                found.append("Datum als 2026-12-31 oder 31.12.2026 schreiben")
            elif dots and start and end and start > end:
                found.append("Der Zeitraum endet vor seinem Anfang")
        elif term.field == "band" and term.value.isdigit():
            found.append(f"Band mit Einheit schreiben, z. B. {term.value}m")
    return found


def parse(text: str) -> list[Term]:
    return [term for term in map(parse_token, tokens(text)) if term]


def _text(value) -> str:
    if isinstance(value, date):
        return value.strftime("%Y-%m-%d")
    if isinstance(value, time):
        return value.strftime("%H:%M:%S")
    if isinstance(value, float):
        return f"{value:.4f}" if value else ""
    return str(value or "").lower()


def _in_period(day: date | None, value: str) -> bool:
    if day is None:
        return False
    text = day.strftime("%Y-%m-%d")
    start, dots, end = value.partition("..")
    if not dots:
        return text.startswith(value)
    # compare as far as the bound goes: "..2026-06" includes all of June
    return ((not start or text[:len(start)] >= start)
            and (not end or text[:len(end)] <= end))


class Record:
    """A QSO prepared for matching."""

    def __init__(self, qso: QSO, sources: list[tuple[str, str]]) -> None:
        """*sources*: (name, short name) of everything that holds the QSO."""
        self.day = qso.qso_date
        self.sources = [(n.lower(), s.lower()) for n, s in sources]
        self.values = {name: _text(getattr(qso, name)) for name in _FIELDS}
        self.extra = {k.lower(): str(v).lower() for k, v in qso.extra.items() if v}
        anywhere = [v for k, v in self.values.items()
                    if v and k not in _OWN and not k.startswith("my_")]
        anywhere += [v for k, v in self.extra.items()
                     if not k.startswith(("app_", "my_"))]
        anywhere += [name for name, _ in self.sources]
        self.anywhere = "\n".join(anywhere)

    def _has(self, term: Term) -> bool:
        field, value = term.field, term.value
        if not field:
            return value in self.anywhere
        if field == "datum":
            return _in_period(self.day, value)
        if field == "quelle":
            return any(value == short or value in name
                       for name, short in self.sources)
        found = self.values.get(field) or self.extra.get(field, "")
        if field == "mode":
            if term.exact:
                return value in (found, self.values["submode"])
            return value in found or value in self.values["submode"]
        if term.exact or field in _EXACT:
            return value == found
        return value in found

    def matches(self, terms: list[Term]) -> bool:
        return all(self._has(term) != term.negated for term in terms)
