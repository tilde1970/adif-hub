"""Central QSO store — SQLite-backed, with deduplication and field merging.

Every QSO that passes through the hub is written here first.
Duplicate detection uses a configurable time window:
  same CALL + BAND + MODE, time_on within ±window_seconds → merge fields.

When merging, the existing record keeps its non-empty fields;
empty fields are filled from the incoming QSO.
Exception: QSL/upload status fields always take the latest non-empty value.
"""

from __future__ import annotations

import copy
import logging
import re
import sqlite3
import threading
from dataclasses import fields as dc_fields
from datetime import date, time, datetime, timedelta
from pathlib import Path

from .adif_modes import ADIF_VERSION, to_hub
from .qso import QSO

log = logging.getLogger(__name__)

_DB_VERSION = 1

# Generic/parent MODE values that should be replaced by a more specific name
# when a better one arrives from another source.
# E.g. LoTW exports MODE=DATA or MODE=MFSK for FT4/FT8 QSOs;
# WSJT-X exports MODE=FT4 / MODE=FT8 directly.
_GENERIC_MODES = frozenset({
    "DATA", "MFSK", "DIGI", "PKT",
})

# Non-standard / program-specific mode synonyms → canonical ADIF mode name.
# Keys are compared case-insensitively at runtime.
_MODE_ALIASES: dict[str, str] = {
    # FSQ (Fast Simple QSO) variants.
    # QLog and other loggers use MODE=FSQCALL; normalise to ADIF "FSQ".
    # FT2 and FT4 are modes of their own and must not be aliased to FSQ.
    "FSQCALL": "FSQ",
    # Olivia with bandwidth/speed qualifiers
    "OLIVIA 4/125":   "OLIVIA",
    "OLIVIA 8/250":   "OLIVIA",
    "OLIVIA 16/500":  "OLIVIA",
    "OLIVIA 32/1000": "OLIVIA",
}

# ---------------------------------------------------------------------------
# Source priority tiers — lower number = higher authority.
#
# Tier 1  Radio / modem software  — reports exactly what the radio heard;
#         most accurate for mode, frequency and signal reports.
# Tier 2  Desktop logging programs — add contact details (name, QTH, …)
#         but may round or re-classify mode/freq.
# Tier 3  Online logbooks / confirmation services — reflect whatever the
#         remote station submitted; least authoritative for signal data.
# ---------------------------------------------------------------------------
_SOURCE_TIER: dict[str, int] = {
    # Keys are lower-case source IDs *and* the labels used in QSO._source.
    # Tier 1 — radio / modem software
    "wsjtx": 1, "wsjtx_adif": 1, "wsjt-x": 1, "wsjt-x adif": 1,
    "mshv": 1, "mshv_adif": 1, "mshv adif": 1,
    "fldigi": 1,
    # Tier 2 — desktop logging programs
    "qlog": 2, "log4om": 2, "cqrlog": 2,
    # Tier 3 — online services
    "lotw": 3, "eqsl": 3, "clublog_source": 3,
    "qrz_logbook": 3, "qrz.com": 3, "wavelog": 3, "hamqth": 3,
}
_DEFAULT_TIER = 2   # fallback for unknown source IDs


def _source_tier(source_id: str) -> int:
    """Return the priority tier for *source_id* (1 = highest authority).

    Compound values ("WSJT-X+QLog") rank as their most authoritative part.
    """
    if not source_id:
        return _DEFAULT_TIER
    tiers = []
    for part in source_id.lower().split("+"):
        if part.startswith("adif:") or part.endswith((".adi", ".adif")):
            tiers.append(1)   # ADIF file imports — typically from radio software
        else:
            tiers.append(_SOURCE_TIER.get(part, _DEFAULT_TIER))
    return min(tiers)


# Fields where a higher-priority (lower tier) source may overwrite the
# existing value even when it is non-empty.  These are the signal-quality
# fields that radio software reports most accurately.
_PRIORITY_FIELDS = frozenset({
    "mode", "submode", "freq", "freq_rx", "rst_sent", "rst_rcvd",
})

# Fields where the latest non-empty value always wins (QSL confirmations etc.)
_ALWAYS_UPDATE = frozenset({
    "lotw_qsl_sent", "lotw_qsl_rcvd", "lotw_qslsdate", "lotw_qslrdate",
    "eqsl_qsl_sent", "eqsl_qsl_rcvd", "eqsl_qslsdate", "eqsl_qslrdate",
    "dcl_qsl_sent",  "dcl_qsl_rcvd",  "dcl_qslsdate",  "dcl_qslrdate",
    "qsl_sent", "qsl_rcvd", "qsl_sdate", "qsl_rdate",
    "clublog_qso_upload_status", "clublog_qso_upload_date",
    "hrdlog_qso_upload_status",  "hrdlog_qso_upload_date",
    "qrzcom_qso_upload_status",  "qrzcom_qso_upload_date",
    "qrzcom_qso_download_status","qrzcom_qso_download_date",
    "hamqth_qso_upload_status",  "hamqth_qso_upload_date",
    "wavelog_qso_upload_status",
})

# Fields where a longer value is better (e.g. 6-char grid > 4-char grid)
_LONGER_WINS = frozenset({
    "gridsquare", "gridsquare_ext",
    "my_gridsquare", "my_gridsquare_ext",
})

# Remote-station contact fields where lookup sources (tier > 1) are more
# authoritative than raw ADIF logs from radio software (tier 1).
# A QLog callsign lookup or an online service (QRZ.com, HamQTH, …) knows
# the correct name, QTH, DXCC etc. — they may overwrite whatever a
# tier-1 ADIF file wrote, even if that field was already non-empty.
# (gridsquare is intentionally absent — handled by _LONGER_WINS instead.)
_CONTACT_FIELDS = frozenset({
    "name", "qth", "address", "email", "web", "age",
    "country", "dxcc", "cont", "cqz", "ituz",
    "state", "cnty", "cnty_alt", "region", "ve_prov",
    "pfx", "arrl_sect",
    "iota", "iota_island_id",
    "lat", "lon", "distance",
})

# All ADIF field names from QSO dataclass (excluding private/meta)
_QSO_FIELDS: list[str] = [
    f.name for f in dc_fields(QSO)
    if not f.name.startswith("_") and f.name not in ("extra",)
]


def _date_to_str(d: date | None) -> str | None:
    return d.strftime("%Y%m%d") if d else None


def _time_to_str(t: time | None) -> str | None:
    return t.strftime("%H%M%S") if t else None


def _str_to_date(s: str | None) -> date | None:
    if not s:
        return None
    try:
        return date(int(s[0:4]), int(s[4:6]), int(s[6:8]))
    except (ValueError, IndexError):
        return None


def _str_to_time(s: str | None) -> time | None:
    if not s:
        return None
    s = s.ljust(6, "0")
    try:
        return time(int(s[0:2]), int(s[2:4]), int(s[4:6]))
    except (ValueError, IndexError):
        return None


_PIPE = "\x1f"   # stands for "|" inside a value of the _extra column


def _pack_extra(extra: dict) -> str | None:
    return "|".join(f"{k}={str(v).replace('|', _PIPE)}"
                    for k, v in extra.items()) or None


def _qso_to_row(qso: QSO) -> dict:
    row: dict = {}
    for name in _QSO_FIELDS:
        val = getattr(qso, name)
        if name == "qso_date":
            row[name] = _date_to_str(val)
        elif name in ("time_on", "time_off"):
            row[name] = _time_to_str(val)
        elif isinstance(val, float):
            row[name] = val
        else:
            row[name] = str(val) if val is not None and val != "" else None
    # Extra fields as pipe-separated key=value pairs
    row["_extra"] = _pack_extra(qso.extra)
    # _source is stored but not exported to ADIF
    row["_source"] = qso._source
    return row


def _row_to_qso(row: sqlite3.Row) -> QSO:
    d = dict(row)
    qso = QSO()
    for name in _QSO_FIELDS:
        val = d.get(name)
        if val is None:
            continue
        if name == "qso_date":
            setattr(qso, name, _str_to_date(val))
        elif name in ("time_on", "time_off"):
            setattr(qso, name, _str_to_time(val))
        elif name == "freq":
            try:
                qso.freq = float(val)
            except (ValueError, TypeError):
                pass
        else:
            setattr(qso, name, str(val))
    # Extra fields
    extra_raw = d.get("_extra") or ""
    for part in extra_raw.split("|"):
        if "=" in part:
            k, _, v = part.partition("=")
            qso.extra[k] = v.replace(_PIPE, "|")
    qso._source = d.get("_source") or ""
    qso._db_id = d.get("id")
    qso._merged = int(d.get("_merged") or 0)
    return qso


# Status values only ever move "up" during a startup catch-up.
_STATUS_RANK = {"I": 0, "N": 1, "M": 2, "R": 2, "Q": 2, "Y": 3, "V": 4}


def _is_status_field(name: str) -> bool:
    return name.endswith(("_sent", "_rcvd", "_upload_status", "_download_status"))


def _is_downgrade(current, value: str) -> bool:
    """True if *value* would take back a QSL/upload status.

    Logbooks report "N" as their default, so it must not replace a
    confirmation. "M" (modified) and "I" (ignore) are deliberate settings.
    """
    old = _STATUS_RANK.get(str(current or "").upper())
    new = _STATUS_RANK.get(value.upper())
    if old is None or new is None or value.upper() in ("M", "I"):
        return False
    return new < old


def _separate_contacts(a: dict, b: dict) -> bool:
    """True if two rows were clearly made under different circumstances.

    A different own callsign, own locator (4 characters), satellite or
    propagation mode means two contacts, even at the same time. A value
    missing on one side says nothing.
    """
    for name, length in (("station_callsign", None), ("my_gridsquare", 4),
                         ("sat_name", None), ("prop_mode", None)):
        one = str(a.get(name) or "").upper()[:length]
        two = str(b.get(name) or "").upper()[:length]
        if one and two and one != two:
            return True
    return False


def _seconds_apart(a: dict, b: dict) -> float:
    """Time between two rows; rows without a time sort last."""
    try:
        one, two = (datetime.strptime(
            r["qso_date"] + r["time_on"].ljust(6, "0"), "%Y%m%d%H%M%S")
            for r in (a, b))
    except (KeyError, TypeError, ValueError, AttributeError):
        return float("inf")
    return abs((one - two).total_seconds())


def _online_only(source: str | None) -> bool:
    return _source_tier(source or "") == 3


def _same_exchange(a: dict, b: dict) -> bool:
    """One contact with a wrong mode at an online service.

    Holds if exactly one side is known only to online services, and time,
    both reports and frequency agree.  Call and band are the caller's job.
    The frequency keeps e.g. a real FT8 and FT4 contact apart.
    """
    if _online_only(a.get("_source")) == _online_only(b.get("_source")):
        return False
    for name in ("rst_sent", "rst_rcvd"):
        if not a.get(name) or str(a[name]).upper() != str(b.get(name) or "").upper():
            return False
    try:
        if abs(float(a["freq"]) - float(b["freq"])) > 0.001:
            return False
    except (KeyError, TypeError, ValueError):
        return False
    return not _separate_contacts(a, b)


_CALL_END = re.compile(r"\d[A-Z]+$")


def _base_call(call: str | None) -> str:
    """The call without portable prefix or suffix: OE/SQ5TDW/P → SQ5TDW."""
    parts = (call or "").upper().split("/")
    # A prefix like EA8 or SV9 ends in a digit, a call in letters.
    calls = [p for p in parts if len(p) >= 3 and _CALL_END.search(p)] or parts
    # of two equally long ones the later: the prefix comes first
    return max(reversed(calls), key=len)


def _call_variant(a: dict, b: dict) -> bool:
    """One contact whose call lacks (or has another) prefix or suffix online.

    Holds if exactly one side is known only to online services, and base call,
    band and mode agree.  The time window is the caller's job.
    """
    return (_online_only(a.get("_source")) != _online_only(b.get("_source"))
            and (a.get("call") or "").upper() != (b.get("call") or "").upper()
            and _base_call(a.get("call")) == _base_call(b.get("call"))
            and (a.get("band") or "").lower() == (b.get("band") or "").lower()
            and _mode_key(a.get("mode")) == _mode_key(b.get("mode"))
            and not _separate_contacts(a, b))


def _adopt_logged_call(existing: dict, incoming: "QSO") -> bool:
    """The call of the local log counts, not the one of an online service."""
    old = (existing.get("call") or "").upper()
    if (not _online_only(existing.get("_source")) or _online_only(incoming._source)
            or old == incoming.call.upper()
            or _base_call(old) != _base_call(incoming.call)):
        return False
    existing["call"] = incoming.call
    return True


# Status another logbook may know earlier than the hub, with the date of each.
_UPGRADABLE = {
    "lotw_qsl_sent": "lotw_qslsdate", "lotw_qsl_rcvd": "lotw_qslrdate",
    "eqsl_qsl_sent": "eqsl_qslsdate", "eqsl_qsl_rcvd": "eqsl_qslrdate",
    "qsl_rcvd": "qsl_rdate",
    "dcl_qsl_sent": "dcl_qslsdate", "dcl_qsl_rcvd": "dcl_qslrdate",
    "qrzcom_qso_upload_status": "qrzcom_qso_upload_date",
    "hrdlog_qso_upload_status": "hrdlog_qso_upload_date",
    "clublog_qso_upload_status": "clublog_qso_upload_date",
    "hamqth_qso_upload_status": "hamqth_qso_upload_date",
}


def status_upgrades(current: "QSO", incoming: "QSO") -> dict[str, str]:
    """Fields that *incoming* reports as sent or confirmed and *current* lacks.

    Only ever towards "yes" (and "Y" → "V", verified).  "V" and "M" already
    say more than "Y", "I" means: ignore, set on purpose.
    """
    fields: dict[str, str] = {}
    for name, date_name in _UPGRADABLE.items():
        value = str(getattr(incoming, name, "") or "").upper()
        have = str(getattr(current, name, "") or "").upper()
        if (value not in ("Y", "V") or have in ("V", "M", "I")
                or have == value):
            continue
        fields[name] = value
        day = getattr(incoming, date_name, "")
        if day and not getattr(current, date_name, ""):
            fields[date_name] = day
    return fields


def _closest_match(rows, qso: "QSO") -> dict | None:
    """The row nearest in time that can be the same contact as *qso*."""
    wanted = _qso_to_row(qso)
    matches = [dict(r) for r in rows if not _separate_contacts(dict(r), wanted)]
    return min(matches, key=lambda r: _seconds_apart(r, wanted), default=None)


def _fill_from_catchup(existing: dict, incoming: QSO) -> bool:
    """Take over what a re-read source log adds to a known record.

    Fills empty fields and upgrades QSL/upload status (N → Y → V).  Existing
    values are otherwise never replaced, because the log may be outdated.
    Returns True if *existing* was changed.
    """
    changed = _adopt_logged_call(existing, incoming)
    changed = _prefer_ft4(existing, existing.get("mode"), incoming.mode) or changed
    # the log knows the mode better than the service the record came from
    if (_online_only(existing.get("_source")) and not _online_only(incoming._source)
            and incoming.mode and incoming.mode.upper() not in _GENERIC_MODES
            and _mode_key(incoming.mode) != _mode_key(existing.get("mode"))):
        existing["mode"], existing["submode"] = incoming.mode, incoming.submode or None
        changed = True
    # every log the contact is found in counts as a source
    sources = [s for s in (existing.get("_source") or "").split("+") if s]
    new = [s for s in (incoming._source or "").split("+") if s and s not in sources]
    if new:
        existing["_source"] = "+".join(sources + new)
        changed = True
    for name, value in _qso_to_row(incoming).items():
        if name.startswith("_") or name in (
                "call", "band", "mode", "submode", "qso_date", "time_on",
                "qso_date_off", "time_off"):
            continue
        if value is None or value == "" or value == 0:
            continue
        current = existing.get(name)
        if current is None or current == "":
            existing[name] = value
            changed = True
        elif _is_status_field(name):
            old = _STATUS_RANK.get(str(current).upper())
            new = _STATUS_RANK.get(str(value).upper())
            if old is not None and new is not None and new > old:
                existing[name] = value
                changed = True
    return changed


def _merge_into(existing: dict, incoming: QSO,
                incoming_tier: int = _DEFAULT_TIER,
                existing_tier: int = _DEFAULT_TIER) -> tuple[dict, bool]:
    """Merge incoming QSO fields into existing row dict.

    Rules (evaluated in order for each field):
      1. _ALWAYS_UPDATE    → latest non-empty value wins, status is never taken back
      2. _LONGER_WINS      → a more precise locator of the same place wins
      3. _PRIORITY_FIELDS  → higher-tier source overwrites; same/lower fills empty
                             (mode also upgrades generic → specific regardless of tier)
      4. Identity fields   → never overwritten (call, band, dates)
      5. _from_update      → any non-empty value overwrites (explicit user edit)
      6. Everything else   → fill if existing is empty
    """
    changed = _adopt_logged_call(existing, incoming)

    # Core identity fields — never overwritten by any automatic merge.
    # Note: "mode" is intentionally absent; it is handled by _PRIORITY_FIELDS.
    _IDENTITY = frozenset({
        "call", "band", "qso_date", "time_on", "qso_date_off", "time_off",
    })

    old_mode = existing.get("mode")
    # A submode belongs to its mode: don't mix those of two different modes.
    other_mode = bool(incoming.mode and old_mode
                      and _mode_key(incoming.mode) != _mode_key(old_mode))
    # "DATA" or "MFSK" says less than the mode already stored
    vaguer = (other_mode and incoming.mode.upper() in _GENERIC_MODES
              and old_mode.upper() not in _GENERIC_MODES)
    if (other_mode and not vaguer and _online_only(existing.get("_source"))
            and not _online_only(incoming._source) and existing.get("submode")):
        existing["submode"] = None
        changed = True
    # An online service never replaces what a logbook program says about the
    # other station: services often deliver mis-encoded or cut-off text.
    keep_logbook = incoming_tier == 3 and any(
        _source_tier(part) == 2
        for part in (existing.get("_source") or "").split("+") if part)
    is_update = getattr(incoming, "_from_update", False)
    higher_priority = incoming_tier < existing_tier   # strictly better source

    for name in _QSO_FIELDS:
        val = getattr(incoming, name)
        # Normalise to string
        if isinstance(val, date) and not isinstance(val, datetime):
            str_val = _date_to_str(val)
        elif isinstance(val, time):
            str_val = _time_to_str(val)
        elif isinstance(val, float):
            str_val = str(val) if val else None
        else:
            str_val = str(val) if val is not None and val != "" else None

        if not str_val:
            continue

        current = existing.get(name)

        if vaguer and name in ("mode", "submode"):
            continue

        if (name == "submode" and other_mode and _online_only(incoming._source)
                and not _online_only(existing.get("_source"))):
            continue

        if name in _ALWAYS_UPDATE:
            if current != str_val and not (
                    _is_status_field(name) and _is_downgrade(current, str_val)):
                existing[name] = str_val
                changed = True

        elif name in _LONGER_WINS:
            old, new = str(current or "").upper(), str_val.upper()
            # A longer locator only refines the same place. A different one
            # needs a better source or a user edit.
            if (not old or (new.startswith(old) and new != old)
                    or ((higher_priority or is_update)
                        and not old.startswith(new))):
                existing[name] = str_val
                changed = True

        elif name in _CONTACT_FIELDS:
            # Lookup sources (tier 2: logbook programs, tier 3: online services)
            # are more authoritative for contact data than raw radio logs (tier 1).
            # Between equals the first value stays, unless it is a user edit.
            lookup_wins = (incoming_tier > 1 and existing_tier == 1
                           and not (keep_logbook and current))
            if (is_update or lookup_wins) and current != str_val:
                existing[name] = str_val
                changed = True
            elif not current:
                existing[name] = str_val
                changed = True

        elif name in _PRIORITY_FIELDS:
            if higher_priority or is_update:
                # More authoritative source or a user edit: overwrite even non-empty values.
                if current != str_val:
                    existing[name] = str_val
                    changed = True
            elif name == "mode":
                # Same/lower priority: still upgrade generic → specific mode.
                current_generic = (not current or current.upper() in _GENERIC_MODES)
                incoming_specific = str_val.upper() not in _GENERIC_MODES
                if current_generic and incoming_specific and current != str_val:
                    existing[name] = str_val
                    changed = True
            elif not current:
                existing[name] = str_val
                changed = True

        elif name in _IDENTITY:
            pass

        elif is_update:
            if current != str_val:
                existing[name] = str_val
                changed = True

        else:
            if not current:
                existing[name] = str_val
                changed = True

    # Merge extra fields (fill-if-empty)
    # If a key matches a known QSO column that is currently NULL, promote it
    # to the proper column rather than (only) storing it in _extra.
    if incoming.extra:
        existing_extra: dict = {}
        for part in (existing.get("_extra") or "").split("|"):
            if "=" in part:
                k, _, v = part.partition("=")
                existing_extra[k] = v
        before = dict(existing_extra)
        for k, v in incoming.extra.items():
            if not v:
                continue
            if k in _QSO_FIELDS and not existing.get(k):
                # Promote to proper column — visible to all consumers
                existing[k] = v
                changed = True
            elif (k not in existing_extra or not existing_extra[k]
                  or (k == "app_qrzlog_status" and v.upper() == "C")):
                existing_extra[k] = v   # a confirmation is never taken back
        if existing_extra != before:
            existing["_extra"] = "|".join(
                f"{k}={v}" for k, v in existing_extra.items()
            )
            changed = True

    # Track all contributing sources (e.g. "WSJT-X+QLog").
    # Both existing and incoming may already be compound strings — split
    # both, merge into an ordered-unique list, then rejoin.
    incoming_src = incoming._source
    current_src = existing.get("_source") or ""
    all_parts = [s for s in current_src.split("+") if s]
    for part in (s for s in incoming_src.split("+") if s):
        if part not in all_parts:
            all_parts.append(part)
    new_src = "+".join(all_parts)
    if new_src != current_src:
        existing["_source"] = new_src
        changed = True

    # After the field rules: the source priority must not bring MFSK16 back.
    changed = _prefer_ft4(existing, old_mode, incoming.mode) or changed

    return existing, changed


# Some logs label FT4 contacts "MFSK16".  Both count as the same mode when
# looking for duplicates, and the merged record says FT4.  A lone MFSK16
# contact keeps its mode: it is a real mode, too.
def _mode_key(mode: str | None) -> str:
    mode = (mode or "").upper()
    return "FT4" if mode == "MFSK16" else mode


_MODE_KEY_SQL = "CASE UPPER(mode) WHEN 'MFSK16' THEN 'FT4' ELSE UPPER(mode) END"


def _prefer_ft4(existing: dict, old_mode: str | None, incoming_mode: str) -> bool:
    """Set the merged record to FT4 if the two sides were FT4 and MFSK16."""
    if {(old_mode or "").upper(), incoming_mode.upper()} != {"FT4", "MFSK16"}:
        return False
    existing["mode"] = "FT4"
    return old_mode != "FT4"


# Seconds a get_all() result stays cached.
_CACHE_TTL_S = 30.0


class QsoStore:
    """SQLite-backed persistent QSO store with deduplication and merging."""

    def __init__(self, db_path: str | Path,
                 time_window_s: int = 120) -> None:
        """
        Args:
            db_path: path to the SQLite file (created if absent)
            time_window_s: seconds within which two contacts are considered
                           duplicates (default: 120 = ±2 minutes)
        """
        self.db_path = Path(db_path)
        self.time_window_s = time_window_s
        self._lock = threading.Lock()       # serialises all write operations
        self._rlock = threading.Lock()      # serialises the read connection
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

        # get_all() cache, keyed by (order, min_sources). Converting SQL rows
        # to QSO objects is pure-Python and CPU-bound (~0.1ms/row); at
        # startup several components (GUI table, UAAC/Wavelog outputs) each
        # call get_all() for the full table within the same second, and
        # under the GIL that work doesn't parallelise — it just queues up
        # and multiplies wall-clock time. Caching avoids repeating it.
        # Invalidated on every write (see _invalidate_read_cache()).
        self._read_cache_lock = threading.Lock()
        self._read_cache: dict[tuple[str, int], list[QSO]] = {}
        # "Singleflight" guard: if several threads miss the cache for the same
        # key at once (e.g. at startup, GUI + UAAC + Wavelog all call
        # get_all() within milliseconds of each other), only the first
        # ("leader") actually queries+converts; the rest wait on its Event
        # and reuse the result instead of redoing the same CPU-bound work
        # concurrently (which the GIL would serialise anyway, just slower).
        self._read_cache_inflight: dict[tuple[str, int], threading.Event] = {}
        self._read_cache_generation = 0
        self._read_cache_timer: threading.Timer | None = None

        # Write connection — held by _lock during every mutation
        self._conn = sqlite3.connect(
            str(self.db_path),
            check_same_thread=False,
            detect_types=sqlite3.PARSE_DECLTYPES,
        )
        self._conn.row_factory = sqlite3.Row

        # Separate read-only connection — WAL allows concurrent readers + writer
        # without contention, so reads never block writes and vice-versa.
        self._rconn = sqlite3.connect(
            str(self.db_path),
            check_same_thread=False,
            detect_types=sqlite3.PARSE_DECLTYPES,
        )
        self._rconn.row_factory = sqlite3.Row

        self._init_schema()
        log.info("QsoStore opened: %s  (window=%ds)", self.db_path, time_window_s)

    # ------------------------------------------------------------------
    # Schema
    # ------------------------------------------------------------------

    def _init_schema(self) -> None:
        cols = ",\n    ".join(
            f"{name} REAL" if name in ("freq", "freq_rx") else f'"{name}" TEXT'
            for name in _QSO_FIELDS
        )
        with self._lock:
            self._conn.executescript(f"""
                CREATE TABLE IF NOT EXISTS qsos (
                    id      INTEGER PRIMARY KEY AUTOINCREMENT,
                    {cols},
                    _extra  TEXT,
                    _source TEXT,
                    _merged INTEGER DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_call_band_mode
                    ON qsos (call, band, mode);
                CREATE INDEX IF NOT EXISTS idx_date_time
                    ON qsos (qso_date, time_on);
                PRAGMA journal_mode=WAL;
                PRAGMA synchronous=NORMAL;
                PRAGMA busy_timeout=5000;
                PRAGMA cache_size=-64000;
            """)
        # Apply performance / concurrency PRAGMAs to the read connection too.
        # busy_timeout lets the reader retry for up to 5 s before giving up.
        with self._rlock:
            for stmt in (
                "PRAGMA journal_mode=WAL",
                "PRAGMA synchronous=NORMAL",
                "PRAGMA busy_timeout=5000",
                "PRAGMA cache_size=-64000",
            ):
                self._rconn.execute(stmt)
            # Add any columns missing due to QSO dataclass expansion
            existing = {
                row[1]
                for row in self._conn.execute("PRAGMA table_info(qsos)").fetchall()
            }
            for name in _QSO_FIELDS:
                if name not in existing:
                    col_type = "REAL" if name in ("freq", "freq_rx") else "TEXT"
                    self._conn.execute(
                        f'ALTER TABLE qsos ADD COLUMN "{name}" {col_type}'
                    )
                    log.info("Store: added column %s", name)
            # Source-priority column — added in a later migration.
            if "_priority" not in existing:
                self._conn.execute(
                    "ALTER TABLE qsos ADD COLUMN \"_priority\" INTEGER DEFAULT 99"
                )
                log.info("Store: added column _priority")
            # Normalise any alias mode values already in the DB so that
            # future dedup matches work correctly.
            for alias, canonical in _MODE_ALIASES.items():
                self._conn.execute(
                    "UPDATE qsos SET mode = ? WHERE UPPER(mode) = UPPER(?)",
                    (canonical, alias),
                )
            self._conn.commit()
        self._migrate_source_names()
        self._migrate_priorities()
        self._migrate_mfsk16()
        self._migrate_qsl_dates()
        self._migrate_submodes()
        self._migrate_calls_and_bands()
        self._migrate_lotw_sent()
        with self._lock:
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS deleted "
                "(call TEXT, band TEXT, mode TEXT, qso_date TEXT, minute TEXT)")
            # local logs: was their history read completely at least once?
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS history "
                "(source TEXT PRIMARY KEY, complete INTEGER)")
            self._conn.commit()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def insert_or_merge(self, qso: QSO) -> tuple[QSO, str]:
        """Store a QSO with dedup+merge.

        Returns:
            (stored_qso, action) where action is one of:
            'inserted'  — new record added
            'merged'    — existing record updated with new fields
            'duplicate' — exact duplicate, nothing changed
        """
        if not qso.call:
            return qso, "skipped"

        incoming_tier = _source_tier(qso._source or "")

        with self._lock:
            if qso._previous is not None:
                self._follow_edit(qso._previous, qso)
            duplicate = self._find_duplicate(qso)
            if duplicate is None:
                if self._was_deleted(qso):
                    return qso, "skipped"
                self._insert(qso, tier=incoming_tier)
                return qso, "inserted"

            row_id, row_dict = duplicate
            if qso._catchup:
                if not _fill_from_catchup(row_dict, qso):
                    return _row_to_qso(row_dict), "duplicate"
                columns = {k: v for k, v in row_dict.items() if k != "id"}
                self._write_columns(row_id, columns)
                return _row_to_qso(row_dict), "merged"
            existing_tier = int(row_dict.get("_priority") or _DEFAULT_TIER)
            updated, changed = _merge_into(row_dict, qso, incoming_tier, existing_tier)
            # Promote stored priority if incoming source is more authoritative.
            if incoming_tier < existing_tier:
                updated["_priority"] = incoming_tier
                changed = True
            if changed:
                self._update(row_id, updated)
                merged_qso = _row_to_qso(
                    self._conn.execute(
                        "SELECT * FROM qsos WHERE id=?", (row_id,)
                    ).fetchone()
                )
                return merged_qso, "merged"
            return _row_to_qso(
                self._conn.execute(
                    "SELECT * FROM qsos WHERE id=?", (row_id,)
                ).fetchone()
            ), "duplicate"

    def _follow_edit(self, previous: QSO, qso: QSO) -> None:
        """Move the record along when call, band or time were corrected.

        Caller holds _lock.
        """
        old, new = _qso_to_row(previous), _qso_to_row(qso)
        names = ("call", "band", "qso_date", "time_on")
        changes = {n: new.get(n) for n in names
                   if new.get(n) and new.get(n) != old.get(n)}
        if not changes:
            return
        found = self._find_duplicate(previous)
        if found is None:
            return
        self._remember_deleted(found[1])   # the wrong entry must not return
        self._write_columns(found[0], changes)

    def _remember_deleted(self, row: dict) -> None:
        """Note a removed contact so a re-read log does not bring it back."""
        self._conn.execute(
            "INSERT INTO deleted (call, band, mode, qso_date, minute) "
            "VALUES (?,?,?,?,?)", self._deleted_key(row))

    @staticmethod
    def _deleted_key(row: dict) -> tuple:
        return ((row.get("call") or "").upper(), (row.get("band") or "").lower(),
                _mode_key(row.get("mode")), row.get("qso_date") or "",
                (row.get("time_on") or "")[:4])

    def _was_deleted(self, qso: QSO) -> bool:
        key = self._deleted_key(_qso_to_row(qso))
        where = "call=? AND band=? AND mode=? AND qso_date=? AND minute=?"
        if not self._conn.execute(
                f"SELECT 1 FROM deleted WHERE {where}", key).fetchone():
            return False
        # A contact logged right now by the radio software is a new one.
        if qso._live and (qso._source or "").lower() in ("wsjtx", "wsjt-x", "mshv"):
            self._conn.execute(f"DELETE FROM deleted WHERE {where}", key)
            self._conn.commit()
            return False
        return True

    def history_known(self, source: str) -> bool:
        """True if the history of log *source* has been read completely before.

        Only then is a record unknown to the store a QSO logged while the Hub
        was closed; otherwise it is old history that must not be uploaded.
        """
        with self._lock:
            row = self._conn.execute(
                "SELECT complete FROM history WHERE source=?", (source,)).fetchone()
            if row is not None:
                return bool(row[0])
        known = self.has_source(source)     # databases of older versions
        with self._lock:
            self._conn.execute("INSERT OR IGNORE INTO history VALUES (?,?)",
                               (source, int(known)))
            self._conn.commit()
        return known

    def history_done(self, source: str) -> None:
        with self._lock:
            self._conn.execute("INSERT OR REPLACE INTO history VALUES (?,1)", (source,))
            self._conn.commit()

    def is_deleted(self, qso: QSO) -> bool:
        """True if *qso* was deleted and no such record exists any more."""
        key = self._deleted_key(_qso_to_row(qso))
        with self._lock:
            if not self._conn.execute(
                    "SELECT 1 FROM deleted WHERE call=? AND band=? AND mode=? "
                    "AND qso_date=? AND minute=?", key).fetchone():
                return False
            rows = self._conn.execute(
                "SELECT * FROM qsos WHERE UPPER(call)=? AND qso_date=?",
                (key[0], key[3])).fetchall()
        return not any(self._deleted_key(dict(r)) == key for r in rows)

    def restore(self, qsos: list[QSO]) -> None:
        """Forget that these contacts were deleted, so they can come back."""
        with self._lock:
            for qso in qsos:
                self._conn.execute(
                    "DELETE FROM deleted WHERE call=? AND band=? AND mode=? "
                    "AND qso_date=? AND minute=?", self._deleted_key(_qso_to_row(qso)))
            self._conn.commit()

    def merge_records(self, keeper: QSO, dropped: QSO) -> QSO:
        """Store the user's merge result in *keeper*'s row and remove *dropped*."""
        with self._lock:
            old = self._conn.execute(
                "SELECT * FROM qsos WHERE id=?", (keeper._db_id,)).fetchone()
            if old is None:
                raise LookupError(f"QSO nicht mehr in der Datenbank: {keeper}")
            columns = {k: v for k, v in _qso_to_row(keeper).items()
                       if not k.startswith("_") or k == "_extra"}
            sources = [p for q in (old["_source"], dropped._source)
                       for p in (q or "").split("+") if p]
            columns["_source"] = "+".join(dict.fromkeys(sources))
            columns["_merged"] = int(old["_merged"] or 0) + 1
            self._write_columns(keeper._db_id, columns)
            result = _row_to_qso(self._conn.execute(
                "SELECT * FROM qsos WHERE id=?", (keeper._db_id,)).fetchone())
        # outside the lock: delete() takes it itself
        if dropped._db_id is not None and dropped._db_id != keeper._db_id:
            self.delete([dropped._db_id])
        return result

    def _write_columns(self, row_id: int, columns: dict) -> None:
        """Update columns without counting it as a merge (caller holds _lock)."""
        sets = ", ".join(f'"{k}"=?' for k in columns)
        self._conn.execute(f"UPDATE qsos SET {sets} WHERE id=?",
                           list(columns.values()) + [row_id])
        if not self._in_transaction:
            self._conn.commit()
        self._invalidate_read_cache()

    def set_fields(self, qso: QSO, fields: dict[str, str],
                   source: str = "") -> QSO | None:
        """Set (or clear, with "") *fields* on the stored record matching *qso*.

        Returns the updated record, or None if nothing matched or changed.
        """
        unknown = [k for k in fields if k not in _QSO_FIELDS]
        if unknown:
            raise ValueError(f"unknown QSO fields: {unknown}")
        with self._lock:
            row = None
            if qso._db_id is not None:
                row = self._conn.execute(
                    "SELECT * FROM qsos WHERE id=?", (qso._db_id,)).fetchone()
            if row is None:
                found = self._find_duplicate(qso)
                if found is None:
                    return None
                row = found[1]
            row = dict(row)
            changes = {k: v or None for k, v in fields.items()
                       if row.get(k) != (v or None)}
            sources = [s for s in (row.get("_source") or "").split("+") if s]
            if source and source not in sources:
                changes["_source"] = "+".join(sources + [source])
            if not changes:
                return None
            self._write_columns(row["id"], changes)
            row.update(changes)
            return _row_to_qso(row)

    def upgrade_status(self, qso: QSO) -> QSO | None:
        """Take over "sent" and "confirmed" that *qso* reports for its record.

        Never inserts.  Returns the updated record, or None if nothing changed.
        """
        with self._lock:
            found = self._find_duplicate(qso)
            if found is None:
                return None
            row_id, row = found
            fields = status_upgrades(_row_to_qso(row), qso)
            if not fields:
                return None
            self._write_columns(row_id, fields)
            row.update(fields)
            return _row_to_qso(row)

    def confirm_qrz(self, qso: QSO) -> QSO | None:
        """Note that QRZ.com reports the stored record matching *qso* confirmed.

        Never inserts.  Returns the updated record, or None if nothing changed.
        """
        with self._lock:
            found = self._find_duplicate(qso)
            if found is None:
                log.debug("QRZ-Bestätigung ohne passendes QSO: %s", qso)
                return None
            row_id, row = found
            record = _row_to_qso(row)
            if record.qrz_qsl_rcvd == "Y":
                return None
            record.extra["app_qrzlog_status"] = "C"
            date_ = qso.extra.get("app_qrzlog_qsldate")
            if date_:
                record.extra["app_qrzlog_qsldate"] = date_
            self._write_columns(row_id, {"_extra": _qso_to_row(record)["_extra"]})
            return record

    def _invalidate_read_cache(self) -> None:
        with self._read_cache_lock:
            self._read_cache.clear()
            self._read_cache_generation += 1

    def _schedule_cache_release(self) -> None:
        """Drop the cache later; it only serves bursts.  Hold the cache lock."""
        if self._read_cache_timer:
            self._read_cache_timer.cancel()
        self._read_cache_timer = threading.Timer(
            _CACHE_TTL_S, self._invalidate_read_cache)
        self._read_cache_timer.daemon = True
        self._read_cache_timer.start()

    def get_all(self, order: str = "qso_date ASC, time_on ASC",
                min_sources: int = 0) -> list[QSO]:
        cache_key = (order, min_sources)
        with self._read_cache_lock:
            cached = self._read_cache.get(cache_key)
            if cached is not None:
                # Shallow copies so callers can freely set e.g. qso._live
                # without mutating the cached (or other callers') objects.
                # ``extra`` is shared by reference — no caller mutates it.
                return [copy.copy(q) for q in cached]
            event = self._read_cache_inflight.get(cache_key)
            am_leader = event is None
            if am_leader:
                event = threading.Event()
                self._read_cache_inflight[cache_key] = event
            generation = self._read_cache_generation

        if not am_leader:
            event.wait()
            with self._read_cache_lock:
                cached = self._read_cache.get(cache_key)
            if cached is not None:
                return [copy.copy(q) for q in cached]
            # Leader's result was invalidated before it could be cached
            # (a write landed mid-fetch) — retry, possibly as new leader.
            return self.get_all(order=order, min_sources=min_sources)

        try:
            # Use the dedicated read connection so this never blocks writers.
            with self._rlock:
                if min_sources > 1:
                    rows = self._rconn.execute(
                        f"SELECT * FROM qsos WHERE _merged >= ? ORDER BY {order}",
                        (min_sources - 1,)
                    ).fetchall()
                else:
                    rows = self._rconn.execute(
                        f"SELECT * FROM qsos ORDER BY {order}"
                    ).fetchall()
            result = [_row_to_qso(r) for r in rows]
            with self._read_cache_lock:
                if self._read_cache_generation == generation:
                    self._read_cache[cache_key] = result
                    self._schedule_cache_release()
            return [copy.copy(q) for q in result]
        finally:
            with self._read_cache_lock:
                self._read_cache_inflight.pop(cache_key, None)
            event.set()

    def find_existing(self, qso: QSO,
                      window_s: int | None = None) -> QSO | None:
        """Return the stored QSO matching *qso* by the dedup key, or None.

        Uses the read connection — never blocks writers.
        Returns None when no match is found (e.g. QSO only in remote source).
        """
        if not qso.call or not qso.qso_date:
            return None
        window = window_s or self.time_window_s
        date_val = qso.qso_date
        date_str = date_val.strftime("%Y%m%d") if hasattr(date_val, "strftime") else str(date_val)[:8]
        generic_list = ",".join(f"'{m}'" for m in _GENERIC_MODES)
        band_clause = "AND UPPER(band) = UPPER(?)" if qso.band else ""
        band_params: tuple = (qso.band,) if qso.band else ()
        if qso.time_on:
            time_val = qso.time_on
            if hasattr(time_val, "strftime"):
                from datetime import datetime as _dt
                dt = _dt.combine(date_val, time_val)
            else:
                from datetime import datetime as _dt
                dt = _dt.strptime(f"{date_str}{str(time_val).replace(':','')[:6]:0<6}", "%Y%m%d%H%M%S")
            lo = (dt - timedelta(seconds=window)).strftime("%Y%m%d%H%M%S")
            hi = (dt + timedelta(seconds=window)).strftime("%Y%m%d%H%M%S")
            time_clause = "(time_on IS NOT NULL AND (qso_date || time_on) BETWEEN ? AND ?) OR (time_on IS NULL AND qso_date = ?)"
            time_params = (lo, hi, date_str)
        else:
            time_clause = "qso_date = ?"
            time_params = (date_str,)
        with self._rlock:
            rows = self._rconn.execute(
                f"""SELECT * FROM qsos
                   WHERE UPPER(call) = UPPER(?)
                     {band_clause}
                     AND (
                         {_MODE_KEY_SQL} = ?
                         OR UPPER(?) IN ({generic_list})
                         OR UPPER(mode) IN ({generic_list})
                     )
                     AND ({time_clause})
                """,
                (qso.call,) + band_params + (_mode_key(qso.mode), qso.mode) + time_params,
            ).fetchall()
        match = _closest_match(rows, qso)
        if match is None:
            # a service may lack (or add) a portable prefix or suffix
            wanted = _qso_to_row(qso)
            with self._rlock:
                rows = self._rconn.execute(
                    f"SELECT * FROM qsos WHERE INSTR(UPPER(call), ?) > 0 "
                    f"{band_clause} AND ({time_clause})",
                    (_base_call(qso.call),) + band_params + time_params,
                ).fetchall()
            match = _closest_match(
                [r for r in rows if _call_variant(dict(r), wanted)], qso)
        return _row_to_qso(match) if match else None

    def get_by_ids(self, db_ids: list[int]) -> list[QSO]:
        """Return fresh QSO objects for the given primary keys (preserves order)."""
        if not db_ids:
            return []
        placeholders = ",".join("?" * len(db_ids))
        with self._rlock:
            rows = self._rconn.execute(
                f"SELECT * FROM qsos WHERE id IN ({placeholders})", db_ids
            ).fetchall()
        by_id = {row["id"]: _row_to_qso(row) for row in rows}
        return [by_id[i] for i in db_ids if i in by_id]

    def delete(self, db_ids: list[int]) -> int:
        """Delete QSOs by their primary key. Returns the number of rows removed."""
        if not db_ids:
            return 0
        placeholders = ",".join("?" * len(db_ids))
        with self._lock:
            for row in self._conn.execute(
                    f"SELECT * FROM qsos WHERE id IN ({placeholders})",
                    db_ids).fetchall():
                self._remember_deleted(dict(row))
            cur = self._conn.execute(
                f"DELETE FROM qsos WHERE id IN ({placeholders})", db_ids
            )
            self._conn.commit()
            self._invalidate_read_cache()
        removed = cur.rowcount
        log.info("QsoStore: deleted %d QSO(s)", removed)
        return removed

    def clear_fields(self, db_id: int, field_names: list[str]) -> None:
        """Set the given fields to NULL for a single record.

        This is the only way to erase a value — insert_or_merge silently
        skips empty incoming values, so clearing requires an explicit UPDATE.
        ``field_names`` may contain regular QSO column names or ``extra:<key>``
        for fields stored in the ``_extra`` blob.
        """
        if not db_id:
            return
        col_names = [n for n in field_names
                     if n in _QSO_FIELDS and not n.startswith("extra:")]
        extra_keys = [n[6:] for n in field_names if n.startswith("extra:")]

        with self._lock:
            if col_names:
                set_clause = ", ".join(f"{n} = NULL" for n in col_names)
                self._conn.execute(
                    f"UPDATE qsos SET {set_clause} WHERE id = ?", (db_id,))

            if extra_keys:
                row = self._conn.execute(
                    "SELECT _extra FROM qsos WHERE id = ?", (db_id,)
                ).fetchone()
                if row:
                    extra: dict[str, str] = {}
                    for part in (row[0] or "").split("|"):
                        if "=" in part:
                            k, v = part.split("=", 1)
                            extra[k] = v
                    for k in extra_keys:
                        extra.pop(k, None)
                    new_extra = "|".join(f"{k}={v}" for k, v in extra.items()) or None
                    self._conn.execute(
                        "UPDATE qsos SET _extra = ? WHERE id = ?",
                        (new_extra, db_id))

            self._conn.commit()
            self._invalidate_read_cache()

    def clear(self) -> None:
        """Delete all QSOs from the store (irreversible)."""
        with self._lock:
            self._conn.execute("DELETE FROM qsos")
            self._conn.execute("DELETE FROM deleted")
            self._conn.execute("DELETE FROM history")
            self._conn.execute("DELETE FROM sqlite_sequence WHERE name='qsos'")
            self._conn.commit()
            self._invalidate_read_cache()
        log.info("QsoStore cleared")

    def count(self) -> int:
        with self._rlock:
            return self._rconn.execute(
                "SELECT COUNT(*) FROM qsos"
            ).fetchone()[0]

    def has_source(self, source_id: str) -> bool:
        """Return True if the store already has QSOs from this source.

        Matches both exact values (``"QLog"``) and composite values
        created by multi-source merges (``"WSJT-X+QLog"``, ``"QLog+LoTW"``).
        """
        with self._rlock:
            row = self._rconn.execute(
                """SELECT 1 FROM qsos
                   WHERE _source = ?
                      OR _source LIKE ?
                      OR _source LIKE ?
                      OR _source LIKE ?
                   LIMIT 1""",
                (source_id,
                 f"{source_id}+%",
                 f"%+{source_id}",
                 f"%+{source_id}+%"),
            ).fetchone()
            return row is not None

    def deduplicate(self) -> int:
        """Find and merge near-duplicate rows using the same ±time_window_s
        logic as insert_or_merge().

        Two records are considered duplicates when they share the same
        CALL + BAND + MODE (or one is a generic mode) + QSO_DATE and their
        TIME_ON values are within ±time_window_s seconds of each other.

        The oldest record (smallest id) is kept; all field values from newer
        records are merged into it.  Newer rows are then deleted.

        Returns the number of rows removed.
        """
        with self._lock:
            # Load all rows sorted so near-duplicates are adjacent.
            rows = self._conn.execute(
                f"""SELECT * FROM qsos
                   ORDER BY UPPER(COALESCE(call,'')),
                            UPPER(COALESCE(band,'')),
                            {_MODE_KEY_SQL},
                            COALESCE(qso_date,''),
                            COALESCE(time_on,'')"""
            ).fetchall()

            to_delete: set[int] = set()
            # keep_id → merged row dict (will be written back once at the end)
            to_update: dict[int, dict] = {}
            removed = 0

            for i, raw_a in enumerate(rows):
                row_id_a = raw_a["id"]
                if row_id_a in to_delete:
                    continue
                keep_row = to_update.get(row_id_a, dict(raw_a))
                merged_into_this = 0  # how many rows were absorbed by THIS anchor

                for raw_b in rows[i + 1 :]:
                    row_id_b = raw_b["id"]
                    if row_id_b in to_delete:
                        continue
                    # Rows are sorted: once call/band/mode/date differ we stop.
                    if not self._same_identity(keep_row, dict(raw_b)):
                        break
                    if (not self._within_window(keep_row, dict(raw_b))
                            or _separate_contacts(keep_row, dict(raw_b))):
                        continue
                    # Merge raw_b into keep_row
                    dup_qso = _row_to_qso(raw_b)
                    keep_row, _ = _merge_into(keep_row, dup_qso)
                    to_delete.add(row_id_b)
                    removed += 1
                    merged_into_this += 1

                if merged_into_this:
                    to_update[row_id_a] = keep_row

            for row_id in to_delete:
                self._conn.execute("DELETE FROM qsos WHERE id=?", (row_id,))
            for row_id, row in to_update.items():
                self._update(row_id, row)
            removed += self._merge_wrong_modes()
            removed += self._merge_call_variants()

            self._conn.commit()
            self._invalidate_read_cache()
            log.info("Deduplicate: %d row(s) removed", removed)
            return removed

    def _merge_wrong_modes(self) -> int:
        """Merge online-only rows that differ from a logged contact in mode only.

        Caller holds _lock.
        """
        removed = 0
        rows = self._conn.execute(
            "SELECT id, _source FROM qsos WHERE time_on IS NOT NULL").fetchall()
        for row_id in [r["id"] for r in rows if _online_only(r["_source"])]:
            stray = dict(self._conn.execute(
                "SELECT * FROM qsos WHERE id=?", (row_id,)).fetchone())
            candidates = self._conn.execute(
                """SELECT * FROM qsos WHERE id != ? AND UPPER(call) = UPPER(?)
                   AND UPPER(band) = UPPER(?) AND qso_date = ?
                   AND time_on IS NOT NULL""",
                (row_id, stray["call"], stray["band"], stray["qso_date"])).fetchall()
            matches = [dict(r) for r in candidates
                       if self._within_window(dict(r), stray)
                       and _same_exchange(dict(r), stray)]
            if not matches:
                continue
            keep = min(matches, key=lambda r: _seconds_apart(r, stray))
            merged, _ = _merge_into(keep, _row_to_qso(stray), 3,
                                    int(keep.get("_priority") or _DEFAULT_TIER))
            self._conn.execute("DELETE FROM qsos WHERE id=?", (row_id,))
            self._update(keep["id"], merged)
            removed += 1
        return removed

    def _merge_call_variants(self) -> int:
        """Merge online-only rows that differ from a logged contact in the
        portable prefix or suffix of the call only.  Caller holds _lock.
        """
        removed = 0
        rows = self._conn.execute(
            "SELECT id, _source FROM qsos WHERE time_on IS NOT NULL").fetchall()
        for row_id in [r["id"] for r in rows if _online_only(r["_source"])]:
            stray = dict(self._conn.execute(
                "SELECT * FROM qsos WHERE id=?", (row_id,)).fetchone())
            matches = [dict(r) for r in self._conn.execute(
                "SELECT * FROM qsos WHERE id != ? AND qso_date = ? "
                "AND time_on IS NOT NULL AND INSTR(UPPER(call), ?) > 0",
                (row_id, stray["qso_date"], _base_call(stray["call"])))]
            matches = [m for m in matches
                       if self._within_window(m, stray) and _call_variant(m, stray)]
            if not matches:
                continue
            keep = min(matches, key=lambda r: _seconds_apart(r, stray))
            merged, _ = _merge_into(keep, _row_to_qso(stray), 3,
                                    int(keep.get("_priority") or _DEFAULT_TIER))
            self._conn.execute("DELETE FROM qsos WHERE id=?", (row_id,))
            self._update(keep["id"], merged)
            removed += 1
        return removed

    # ------------------------------------------------------------------
    # Duplicate-detection helpers (shared by insert_or_merge + deduplicate)
    # ------------------------------------------------------------------

    @staticmethod
    def _same_identity(a: dict, b: dict) -> bool:
        """True when two row dicts share call + band + mode (or generic) + date."""
        if (a.get("call") or "").upper() != (b.get("call") or "").upper():
            return False
        if (a.get("qso_date") or "") != (b.get("qso_date") or ""):
            return False
        # Band: if either side is empty, skip the band check
        ba, bb = (a.get("band") or "").upper(), (b.get("band") or "").upper()
        if ba and bb and ba != bb:
            return False
        # Mode: generic modes match anything
        ma, mb = _mode_key(a.get("mode")), _mode_key(b.get("mode"))
        if ma and mb and ma != mb:
            if ma not in _GENERIC_MODES and mb not in _GENERIC_MODES:
                return False
        return True

    def _within_window(self, a: dict, b: dict) -> bool:
        """True when the time_on values of two rows are within time_window_s."""
        ta, tb = a.get("time_on") or "", b.get("time_on") or ""
        if not ta or not tb:
            return True  # One has no time → match by date only
        try:
            def _secs(s: str) -> int:
                s = s.ljust(6, "0")
                return int(s[0:2]) * 3600 + int(s[2:4]) * 60 + int(s[4:6])
            diff = abs(_secs(ta) - _secs(tb))
            if diff > 43200:          # midnight crossing
                diff = 86400 - diff
            return diff <= self.time_window_s
        except (ValueError, IndexError):
            return False

    def _migrate_priorities(self) -> None:
        """One-time: recompute _priority (labels used to rank as tier 2)."""
        with self._lock:
            if self._conn.execute("PRAGMA user_version").fetchone()[0] >= 1:
                return
            rows = self._conn.execute("SELECT id, _source FROM qsos").fetchall()
            self._conn.executemany(
                "UPDATE qsos SET _priority=? WHERE id=?",
                [(_source_tier(r["_source"] or ""), r["id"]) for r in rows])
            self._conn.execute("PRAGMA user_version = 1")
            self._conn.commit()

    def _migrate_mfsk16(self) -> None:
        """One-time: fold "MFSK16" rows into their FT4 twin."""
        with self._lock:
            if self._conn.execute("PRAGMA user_version").fetchone()[0] >= 2:
                return
            removed = 0
            for row in self._conn.execute(
                    "SELECT * FROM qsos WHERE UPPER(mode)='MFSK16'").fetchall():
                for twin in self._conn.execute(
                        "SELECT * FROM qsos WHERE UPPER(mode)='FT4' "
                        "AND UPPER(call)=UPPER(?) AND UPPER(band)=UPPER(?) "
                        "AND qso_date=?",
                        (row["call"], row["band"], row["qso_date"])).fetchall():
                    if (not self._within_window(dict(twin), dict(row))
                            or _separate_contacts(dict(twin), dict(row))):
                        continue
                    merged, _ = _merge_into(dict(twin), _row_to_qso(row))
                    merged["mode"] = "FT4"
                    self._update(twin["id"], merged)
                    self._conn.execute("DELETE FROM qsos WHERE id=?", (row["id"],))
                    removed += 1
                    break
            self._conn.execute("PRAGMA user_version = 2")
            self._conn.commit()
            self._invalidate_read_cache()
            if removed:
                log.info("Store: %d doppelte MFSK16-Zeile(n) mit FT4 zusammengeführt",
                         removed)

    def _migrate_qsl_dates(self) -> None:
        """One-time: QSLRDATE/QSLSDATE used to end up in the unknown fields."""
        with self._lock:
            if self._conn.execute("PRAGMA user_version").fetchone()[0] >= 3:
                return
            for row in self._conn.execute(
                    "SELECT * FROM qsos WHERE _extra LIKE '%qsl_date=%' "
                    "OR _extra LIKE '%qslrdate=%' "
                    "OR _extra LIKE '%qslsdate=%'").fetchall():
                qso = _row_to_qso(row)
                received = qso.extra.pop("qslrdate", "")
                sent = qso.extra.pop("qslsdate", "")
                if not received and not sent:
                    continue
                changes = {"_extra": _pack_extra(qso.extra)}
                # Without paper-QSL status the dates belong to LoTW.
                if received:
                    if qso.qsl_rcvd.upper() == "Y":
                        changes["qsl_rdate"] = qso.qsl_rdate or received
                    elif qso.lotw_qsl_rcvd.upper() in ("Y", "V"):
                        changes["lotw_qslrdate"] = qso.lotw_qslrdate or received
                if sent and qso.qsl_sent.upper() == "Y":
                    changes["qsl_sdate"] = qso.qsl_sdate or sent
                self._write_columns(row["id"], changes)
            self._conn.execute("PRAGMA user_version = 3")
            self._conn.commit()

    _in_transaction = False     # set while a migration must be all or nothing

    def _migrate_submodes(self) -> None:
        """All or nothing: a half-done run could not find the twins again."""
        with self._lock:
            self._in_transaction = True
            try:
                self._migrate_submodes_locked()
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise
            finally:
                self._in_transaction = False

    def _migrate_submodes_locked(self) -> None:
        """Once per ADIF version: one spelling per mode (adif_modes.to_hub).

        Merges rows with their twins from services that spell it differently.
        """
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
        done = self._conn.execute(
            "SELECT value FROM meta WHERE key='adif_modes'").fetchone()
        if done and done[0] == ADIF_VERSION:
            return
        changed = []
        for row in self._conn.execute(
                "SELECT id, mode, submode FROM qsos").fetchall():
            old = (row["mode"] or "", row["submode"] or "")
            new = to_hub(*old)
            if new != old:
                self._write_columns(row["id"], {"mode": new[0],
                                                "submode": new[1] or None})
                changed.append(row["id"])
        removed = 0
        for row_id in changed:
            row = self._conn.execute(
                "SELECT * FROM qsos WHERE id=?", (row_id,)).fetchone()
            if row is None:      # merged into an earlier one
                continue
            row = dict(row)
            twins = [dict(t) for t in self._conn.execute(
                "SELECT * FROM qsos WHERE id != ? AND UPPER(mode)=UPPER(?) "
                "AND UPPER(call)=UPPER(?) AND UPPER(band)=UPPER(?) "
                "AND qso_date=?",
                (row_id, row["mode"], row["call"], row["band"],
                 row["qso_date"]))]
            for twin in twins:
                if (not self._within_window(row, twin)
                        or _separate_contacts(row, twin)):
                    continue
                row, _ = _merge_into(
                    row, _row_to_qso(twin),
                    int(twin.get("_priority") or _DEFAULT_TIER),
                    int(row.get("_priority") or _DEFAULT_TIER))
                self._conn.execute("DELETE FROM qsos WHERE id=?", (twin["id"],))
                removed += 1
            self._update(row_id, row)
        # deleted contacts carry no submode; VARA HF is the usual one
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS deleted "
            "(call TEXT, band TEXT, mode TEXT, qso_date TEXT, minute TEXT)")
        for (mode,) in self._conn.execute(
                "SELECT DISTINCT mode FROM deleted").fetchall():
            new = ("VARA HF" if (mode or "").upper() == "DYNAMIC"
                   else to_hub(mode or "", "")[0])
            if new != (mode or ""):
                self._conn.execute(
                    "UPDATE deleted SET mode=? WHERE mode=?", (new, mode))
        self._conn.execute(
            "INSERT OR REPLACE INTO meta VALUES ('adif_modes', ?)",
            (ADIF_VERSION,))
        self._invalidate_read_cache()
        if removed:
            log.info("Store: %d doppelte Zeile(n) nach Mode-Angleich "
                     "zusammengeführt", removed)

    def _migrate_calls_and_bands(self) -> None:
        """One-time: bands in lower case, call variants of online services merged."""
        with self._lock:
            if self._conn.execute(
                    "SELECT 1 FROM meta WHERE key='call_variants'").fetchone():
                return
            self._conn.execute(
                "UPDATE qsos SET band = LOWER(band) WHERE band != LOWER(band)")
            removed = self._merge_call_variants()
            self._conn.execute("INSERT INTO meta VALUES ('call_variants', '1')")
            self._conn.commit()
            self._invalidate_read_cache()
            if removed:
                log.info("Store: %d doppelte Zeile(n) mit abweichendem "
                         "Rufzeichen-Zusatz zusammengeführt", removed)

    def _migrate_lotw_sent(self) -> None:
        """One-time: what LoTW confirmed was sent there."""
        with self._lock:
            if self._conn.execute(
                    "SELECT 1 FROM meta WHERE key='lotw_sent'").fetchone():
                return
            self._conn.execute(
                "UPDATE qsos SET lotw_qsl_sent='Y' "
                "WHERE UPPER(lotw_qsl_rcvd) IN ('Y','V') "
                "AND UPPER(COALESCE(lotw_qsl_sent,'')) != 'Y'")
            self._conn.execute("INSERT INTO meta VALUES ('lotw_sent', '1')")
            self._conn.commit()
            self._invalidate_read_cache()

    def _migrate_source_names(self) -> None:
        """Normalise legacy filename-based _source values to proper labels.

        Before the label-consistency fix, AdifFileSource wrote QSOs with
        the raw filename (e.g. ``wsjtx_log.adi``) instead of the configured
        label (``WSJT-X ADIF``).  This one-time migration remaps those
        parts in existing rows and deduplicates the result.

        Idempotent: rows that don't contain any known filename are skipped.
        """
        # raw filename → proper label (AdifFileSource default labels)
        remap = {
            "wsjtx_log.adi": "WSJT-X ADIF",
            "mshvlog.adi":   "MSHV ADIF",
        }
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, _source FROM qsos WHERE _source IS NOT NULL"
            ).fetchall()
            updated = 0
            for row in rows:
                src = row[1] or ""
                parts = [s for s in src.split("+") if s]
                new_parts: list[str] = []
                changed = False
                for part in parts:
                    mapped = remap.get(part)
                    if mapped:
                        if mapped not in new_parts:
                            new_parts.append(mapped)
                        changed = True
                    else:
                        if part not in new_parts:
                            new_parts.append(part)
                if changed:
                    new_src = "+".join(new_parts)
                    self._conn.execute(
                        "UPDATE qsos SET _source = ? WHERE id = ?",
                        (new_src, row[0]),
                    )
                    updated += 1
            if updated:
                self._conn.commit()
                log.info("Store: _source-Migration: %d Zeile(n) bereinigt "
                         "(wsjtx_log.adi/mshvlog.adi → korrekte Labels)", updated)

    def close(self) -> None:
        with self._lock:
            self._conn.close()
        with self._rlock:
            self._rconn.close()

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _find_duplicate(self, qso: QSO) -> tuple[int, dict] | None:
        """Return (id, row_dict) of a matching duplicate, or None.

        Mode matching is relaxed: a generic mode (DATA, MFSK …) in
        either the stored or the incoming record matches any other mode
        for the same call/band/time.

        Band matching is relaxed: if the incoming QSO has no band the
        band condition is omitted entirely so that QLog contacts without
        a band value can still match hub records that have band filled in.

        Time matching:
          - Both have time_on  → ±time_window_s window check
          - Stored has no time_on → date-only match (fallback)
          - Incoming has no time_on → date-only match (fallback)
        """
        if not qso.qso_date:
            return None

        generic_list = ",".join(f"'{m}'" for m in _GENERIC_MODES)
        date_str = qso.qso_date.strftime("%Y%m%d")

        # Band filter — skipped when incoming band is unknown
        if qso.band:
            band_clause = "AND UPPER(band) = UPPER(?)"
            band_params: tuple = (qso.band,)
        else:
            band_clause = ""
            band_params = ()

        if qso.time_on:
            dt = datetime.combine(qso.qso_date, qso.time_on)
            lo = (dt - timedelta(seconds=self.time_window_s)).strftime("%Y%m%d%H%M%S")
            hi = (dt + timedelta(seconds=self.time_window_s)).strftime("%Y%m%d%H%M%S")
            time_clause = "(time_on IS NOT NULL AND (qso_date || time_on) BETWEEN ? AND ?) OR (time_on IS NULL AND qso_date = ?)"
            time_params = (lo, hi, date_str)
        else:
            # Incoming has no time — match any record on the same date
            time_clause = "qso_date = ?"
            time_params = (date_str,)

        rows = self._conn.execute(
            f"""SELECT * FROM qsos
               WHERE UPPER(call) = UPPER(?)
                 {band_clause}
                 AND (
                     {_MODE_KEY_SQL} = ?
                     OR UPPER(?) IN ({generic_list})
                     OR UPPER(mode) IN ({generic_list})
                 )
                 AND ({time_clause})
            """,
            (qso.call,) + band_params + (_mode_key(qso.mode), qso.mode) + time_params,
        ).fetchall()

        match = _closest_match(rows, qso)
        if match is None and qso.time_on and qso.band:
            wanted = _qso_to_row(qso)
            wanted["_source"] = qso._source
            others = self._conn.execute(
                f"""SELECT * FROM qsos WHERE UPPER(call) = UPPER(?)
                    {band_clause} AND ({time_clause})""",
                (qso.call,) + band_params + time_params).fetchall()
            match = _closest_match(
                [r for r in others if _same_exchange(dict(r), wanted)], qso)
            if match is None:
                others = self._conn.execute(
                    f"""SELECT * FROM qsos WHERE INSTR(UPPER(call), ?) > 0
                        {band_clause} AND ({time_clause})""",
                    (_base_call(qso.call),) + band_params + time_params).fetchall()
                match = _closest_match(
                    [r for r in others if _call_variant(dict(r), wanted)], qso)
        return (match["id"], match) if match else None

    def _insert(self, qso: QSO, tier: int = _DEFAULT_TIER) -> None:
        row = _qso_to_row(qso)
        row["_priority"] = tier
        cols = ", ".join(f'"{k}"' for k in row.keys())
        placeholders = ", ".join("?" for _ in row)
        cur = self._conn.execute(
            f"INSERT INTO qsos ({cols}) VALUES ({placeholders})",
            list(row.values()),
        )
        self._conn.commit()
        qso._db_id = cur.lastrowid
        self._invalidate_read_cache()

    def _update(self, row_id: int, row: dict) -> None:
        sets = ", ".join(f'"{k}"=?' for k in row if k != "id")
        vals = [v for k, v in row.items() if k != "id"]
        self._conn.execute(
            f'UPDATE qsos SET {sets}, _merged=_merged+1 WHERE id=?',
            vals + [row_id],
        )
        if not self._in_transaction:
            self._conn.commit()
        self._invalidate_read_cache()
