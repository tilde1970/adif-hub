"""ADIF parser and writer.

Supports:
  - ADIF 3.x .adi files (tag-based: <FIELD:length>value)
  - Basic <EOH> / <EOR> record delimiters
  - Streaming parse (yields QSO objects one at a time)
  - Full-file parse (returns list of QSOs)
  - ADIF export (QSO → string / file)

Usage:
    from adif_hub.core.adif_parser import AdifParser, AdifWriter

    for qso in AdifParser.parse_file("log.adi"):
        print(qso)

    with open("out.adi", "w") as fh:
        AdifWriter.write_file(fh, qso_list)
"""

from __future__ import annotations

import re
from datetime import date, time
from dataclasses import fields as dc_fields
from io import StringIO
from pathlib import Path
from typing import Generator, Iterable

from .qso import QSO


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

# Matches <FIELDNAME:length> or <FIELDNAME:length:type>  (case-insensitive)
_TAG_RE = re.compile(
    r"<([A-Za-z_][A-Za-z0-9_]*)(?::(\d+)(?::[A-Za-z]*)?)?>",
    re.IGNORECASE,
)

_QSO_FIELD_NAMES: frozenset[str] = frozenset(
    f.name for f in dc_fields(QSO) if not f.name.startswith("_") and f.name != "extra"
)


def _parse_date(s: str) -> date | None:
    s = s.strip()
    try:
        return date(int(s[0:4]), int(s[4:6]), int(s[6:8]))
    except (ValueError, IndexError):
        return None


def _parse_time(s: str) -> time | None:
    s = s.strip().ljust(6, "0")  # HHMM → HHMMSS
    try:
        return time(int(s[0:2]), int(s[2:4]), int(s[4:6]))
    except (ValueError, IndexError):
        return None


def _raw_fields_to_qso(raw: dict[str, str], source: str = "") -> QSO:
    """Convert a {field_name: raw_value} dict into a typed QSO object."""
    qso = QSO(_source=source)
    extra: dict[str, str] = {}

    for key, value in raw.items():
        lower = key.lower().strip()
        value = value.strip()

        if lower in ("qso_date", "qso_date_off"):
            parsed = _parse_date(value)
            if lower == "qso_date":
                qso.qso_date = parsed
            else:
                # qso_date_off not in dataclass — goes to extra
                extra[lower] = value

        elif lower in ("time_on", "time_off"):
            parsed_t = _parse_time(value)
            if lower == "time_on":
                qso.time_on = parsed_t
            else:
                qso.time_off = parsed_t

        elif lower == "freq":
            try:
                qso.freq = float(value)
            except ValueError:
                extra[lower] = value

        elif lower in _QSO_FIELD_NAMES:
            setattr(qso, lower, value)

        else:
            extra[lower] = value

    qso.extra = extra
    return qso


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------

class AdifParser:
    """Parse ADIF .adi text into QSO objects."""

    @staticmethod
    def parse_string(text: str, source: str = "") -> list[QSO]:
        """Parse a full ADIF string and return a list of QSOs."""
        return list(AdifParser.stream_string(text, source))

    @staticmethod
    def parse_file(path: str | Path, source: str = "") -> list[QSO]:
        """Parse an ADIF file and return a list of QSOs."""
        path = Path(path)
        if not source:
            source = path.name
        text = path.read_text(encoding="utf-8", errors="replace")
        return AdifParser.parse_string(text, source)

    @staticmethod
    def stream_file(path: str | Path, source: str = "") -> Generator[QSO, None, None]:
        """Lazily yield QSOs from an ADIF file."""
        path = Path(path)
        if not source:
            source = path.name
        text = path.read_text(encoding="utf-8", errors="replace")
        yield from AdifParser.stream_string(text, source)

    @staticmethod
    def stream_string(text: str, source: str = "") -> Generator[QSO, None, None]:
        """Lazily yield QSOs from an ADIF string."""
        # Skip header (everything before <EOH>)
        eoh = re.search(r"<EOH>", text, re.IGNORECASE)
        body = text[eoh.end():] if eoh else text

        raw: dict[str, str] = {}
        pos = 0
        length = len(body)

        while pos < length:
            m = _TAG_RE.search(body, pos)
            if m is None:
                break

            tag = m.group(1).upper()
            size = int(m.group(2)) if m.group(2) else 0
            value_start = m.end()
            value = body[value_start: value_start + size]
            pos = value_start + size

            if tag == "EOR":
                if raw:
                    yield _raw_fields_to_qso(raw, source)
                    raw = {}
            else:
                raw[tag] = value

        # Handle file without final <EOR>
        if raw:
            yield _raw_fields_to_qso(raw, source)


# ---------------------------------------------------------------------------
# Writer
# ---------------------------------------------------------------------------

class AdifWriter:
    """Serialize QSO objects to ADIF format."""

    ADIF_VERSION = "3.1.4"

    @staticmethod
    def record(qso: QSO) -> str:
        """Return a single ADIF record string (ending with <EOR>\\n)."""
        parts: list[str] = []
        for name, value in qso.adif_fields.items():
            encoded = str(value)
            parts.append(f"<{name.upper()}:{len(encoded)}>{encoded}")
        parts.append("<EOR>")
        return " ".join(parts) + "\n"

    @staticmethod
    def header(program_id: str = "ADIF Hub", version: str = "0.1.0") -> str:
        from datetime import datetime as _dt, timezone as _tz
        now = _dt.now(_tz.utc).strftime("%Y%m%d %H%M%S")
        lines = [
            f"ADIF export by {program_id} {version}",
            f"<ADIF_VER:{len(AdifWriter.ADIF_VERSION)}>{AdifWriter.ADIF_VERSION}",
            f"<PROGRAMID:{len(program_id)}>{program_id}",
            f"<PROGRAMVERSION:{len(version)}>{version}",
            f"<CREATED_TIMESTAMP:15>{now}",
            "<EOH>",
            "",
        ]
        return "\n".join(lines)

    @staticmethod
    def write_string(qsos: Iterable[QSO],
                     program_id: str = "ADIF Hub",
                     version: str = "0.1.0") -> str:
        """Serialize QSOs to a complete ADIF string."""
        buf = StringIO()
        buf.write(AdifWriter.header(program_id, version))
        for qso in qsos:
            buf.write(AdifWriter.record(qso))
        return buf.getvalue()

    @staticmethod
    def write_file(path: str | Path,
                   qsos: Iterable[QSO],
                   program_id: str = "ADIF Hub",
                   version: str = "0.1.0") -> int:
        """Write QSOs to an ADIF file. Returns the number of records written."""
        path = Path(path)
        count = 0
        with path.open("w", encoding="utf-8") as fh:
            fh.write(AdifWriter.header(program_id, version))
            for qso in qsos:
                fh.write(AdifWriter.record(qso))
                count += 1
        return count
