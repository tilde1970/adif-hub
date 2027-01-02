"""ADIF parser and writer.

Supports:
  - ADIF 3.x .adi files (tag-based: <FIELD:length>value)
  - <EOH> / <EOR> record delimiters
  - Streaming parse (yields QSO objects one at a time, O(1) RAM via mmap)
  - Full-file parse (returns list of QSOs)
  - ADIF export (QSO → string / file)
  - Automatic encoding detection: UTF-8 BOM, UTF-16 BOM, UTF-8 probe, Latin-1

Usage:
    from adif_hub.core.adif_parser import AdifParser, AdifWriter

    for qso in AdifParser.stream_file("log.adi"):
        print(qso)

    with open("out.adi", "w") as fh:
        AdifWriter.write_file(fh, qso_list)
"""

from __future__ import annotations

import mmap
import os
import re
import shutil
from datetime import date, time
from dataclasses import fields as dc_fields
from io import StringIO
from pathlib import Path
from typing import Generator, Iterable

from .. import __version__ as _APP_VERSION
from .qso import QSO, ADIF_NAMES


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

_QSO_FIELD_NAMES: frozenset[str] = frozenset(
    f.name for f in dc_fields(QSO) if not f.name.startswith("_") and f.name != "extra"
)


_FROM_ADIF = {official: internal for internal, official in ADIF_NAMES.items()}


def _detect_encoding(head: bytes) -> str:
    """Return the most likely encoding of an ADIF file.

    Checks for BOM first, then probes for valid UTF-8, and falls back
    to Latin-1 (ISO 8859-1) which accepts all byte values.
    """
    if head[:3] == b"\xef\xbb\xbf":
        return "utf-8-sig"
    if head[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return "utf-16"
    try:
        head.decode("utf-8")
        return "utf-8"
    except UnicodeDecodeError:
        return "latin-1"


def _decode_field(value_bytes: bytes, encoding: str) -> str:
    """Decode a field value, falling back to CP1252 on UTF-8 failures.

    Many older logging programs (JTAlert, Ham Radio Deluxe, etc.) write
    ADIF files in Windows-1252 / Latin-1 even though the ASCII-only header
    passes a UTF-8 probe.  When the primary encoding produces U+FFFD
    replacement characters (□) we retry with CP1252, which is a superset
    of Latin-1 and covers all characters used in European call-sign names.
    """
    text = value_bytes.decode(encoding, errors="replace")
    if "\ufffd" in text and encoding in ("utf-8", "utf-8-sig"):
        try:
            return value_bytes.decode("cp1252")
        except UnicodeDecodeError:
            return value_bytes.decode("latin-1", errors="replace")
    return text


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
        lower = _FROM_ADIF.get(lower, lower)
        value = value.strip()

        if lower == "qso_date":
            qso.qso_date = _parse_date(value)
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


def complete_size(path: Path) -> int:
    """Bytes of *path* up to the end of its last finished record."""
    end = path.read_bytes().lower().rfind(b"<eor>")
    return 0 if end < 0 else end + 5


def read_new_records(path: Path, pos: int) -> tuple[str, int]:
    """(the records finished since byte *pos*, where to continue).

    A record still being written stays for the next call.
    """
    with path.open("rb") as fh:
        fh.seek(pos)
        data = fh.read()
    end = data.lower().rfind(b"<eor>")
    if end < 0:
        return "", pos
    return data[:end + 5].decode("utf-8", errors="replace"), pos + end + 5


def _stream_bytes(
    data: bytes | mmap.mmap,
    encoding: str,
    source: str,
    complete_only: bool = False,
) -> Generator[QSO, None, None]:
    """Core ADIF parser that works directly on a bytes-like object.

    Uses length-delimited field extraction so embedded newlines, angle
    brackets, or any other bytes inside a value are handled correctly.
    No regex — just byte-offset arithmetic for maximum throughput.
    """
    total = len(data)
    pos = 0

    # Skip header: everything up to and including <EOH>
    eoh_pattern = re.compile(rb"<EOH>", re.IGNORECASE)
    m = eoh_pattern.search(data)
    if m:
        pos = m.end()

    raw: dict[str, str] = {}

    while pos < total:
        # Find the next tag opener
        lt = data.find(b"<", pos)
        if lt == -1:
            break

        gt = data.find(b">", lt + 1)
        if gt == -1:
            break  # Truncated tag — stop

        # Decode the tag descriptor as ASCII (tag names are always ASCII)
        try:
            tag_desc = data[lt + 1 : gt].decode("ascii", errors="ignore").strip()
        except Exception:
            pos = gt + 1
            continue

        pos = gt + 1  # Advance past '>'

        if not tag_desc:
            continue

        parts = tag_desc.split(":")
        tag_name = parts[0].upper()

        if tag_name == "EOH":
            # Second EOH (shouldn't happen, but skip gracefully)
            raw = {}
            continue

        if tag_name == "EOR":
            if raw:
                yield _raw_fields_to_qso(raw, source)
                raw = {}
            continue

        # Tags without a length specifier are invalid in ADIF data records
        if len(parts) < 2:
            continue

        try:
            field_len = int(parts[1])
        except ValueError:
            continue

        if field_len < 0:
            continue

        # Extract exactly field_len bytes — handles embedded newlines, etc.
        value_bytes = data[pos : pos + field_len]
        end = pos + field_len

        # Some writers (including ADIF Hub) count characters, not bytes. That
        # shows as left-over text before the next tag after a non-ASCII value.
        if encoding.startswith("utf") and not value_bytes.isascii():
            nxt = data.find(b"<", end)
            nxt = total if nxt == -1 else nxt
            if data[end:nxt].strip():
                text = data[pos:nxt].decode("utf-8", errors="replace")
                if not text[field_len:].strip():
                    value_bytes = text[:field_len].encode("utf-8")
                    end = pos + len(value_bytes)
        pos = end

        value = _decode_field(value_bytes, encoding)
        raw[tag_name] = value

    # Tolerate files that lack a final <EOR>
    if not complete_only and raw:
        yield _raw_fields_to_qso(raw, source)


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
    def stream_file(
        path: str | Path, source: str = "", complete_only: bool = False
    ) -> Generator[QSO, None, None]:
        """Lazily yield QSOs from an ADIF file.

        Uses mmap so only the pages that are actually read get loaded into
        RAM — suitable for files with 100k+ QSOs without memory pressure.
        Encoding is auto-detected (BOM / UTF-8 probe / Latin-1 fallback).
        """
        path = Path(path)
        if not source:
            source = path.name

        with path.open("rb") as fh:
            # Probe the first 8 KiB for encoding detection
            head = fh.read(8192)
            encoding = _detect_encoding(head)

            # Empty file guard — mmap(0) raises ValueError on some platforms
            fh.seek(0, 2)
            file_size = fh.tell()
            if file_size == 0:
                return

            fh.seek(0)
            with mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ) as mm:
                yield from _stream_bytes(mm, encoding, source, complete_only)

    @staticmethod
    def stream_string(text: str, source: str = "") -> Generator[QSO, None, None]:
        """Lazily yield QSOs from an ADIF string.

        Encodes the string to bytes and delegates to the shared byte-based
        parser so both code paths behave identically.
        """
        yield from _stream_bytes(text.encode("utf-8", errors="replace"), "utf-8", source)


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
    def header(program_id: str = "ADIF Hub", version: str = _APP_VERSION) -> str:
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
    def write_string(
        qsos: Iterable[QSO],
        program_id: str = "ADIF Hub",
        version: str = _APP_VERSION,
    ) -> str:
        """Serialize QSOs to a complete ADIF string."""
        buf = StringIO()
        buf.write(AdifWriter.header(program_id, version))
        for qso in qsos:
            buf.write(AdifWriter.record(qso))
        return buf.getvalue()

    @staticmethod
    def write_file(
        path: str | Path,
        qsos: Iterable[QSO],
        program_id: str = "ADIF Hub",
        version: str = _APP_VERSION,
    ) -> int:
        """Write QSOs to an ADIF file. Returns the number of records written."""
        path = Path(path).resolve()     # keep a symlink a symlink
        part = path.with_name(path.name + ".part")
        count = 0
        # the old file stays until the new one is complete
        try:
            with part.open("w", encoding="utf-8") as fh:
                fh.write(AdifWriter.header(program_id, version))
                for qso in qsos:
                    fh.write(AdifWriter.record(qso))
                    count += 1
                fh.flush()
                os.fsync(fh.fileno())
            if path.exists():
                shutil.copymode(path, part)
            os.replace(part, path)
        finally:
            part.unlink(missing_ok=True)
        return count
