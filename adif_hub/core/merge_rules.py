"""How records are compared and merged: source tiers, modes, fields."""

from __future__ import annotations
import re
import sqlite3
from dataclasses import fields as dc_fields
from datetime import date, time, datetime
from .qso import QSO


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


def _unpack_extra(packed: str | None) -> dict[str, str]:
    extra = {}
    for part in (packed or "").split("|"):
        if "=" in part:
            k, _, v = part.partition("=")
            extra[k] = v.replace(_PIPE, "|")
    return extra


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
    qso.extra.update(_unpack_extra(d.get("_extra")))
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
    propagation mode means two contacts, even at the same time. So does
    another sent serial number (a contest dupe is logged too). A value
    missing on one side says nothing.
    """
    for name, length in (("station_callsign", None), ("my_gridsquare", 4),
                         ("sat_name", None), ("prop_mode", None)):
        one = str(a.get(name) or "").upper()[:length]
        two = str(b.get(name) or "").upper()[:length]
        if one and two and one != two:
            return True
    # "001" and "1" are the same number
    one, two = (str(r.get("stx") or "").strip().lstrip("0") for r in (a, b))
    return bool(one and two and one != two)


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
    # of two the later: a prefix like VP2E comes before the call
    return calls[-1]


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


def _online_grid(a: dict, b: dict) -> bool:
    """One contact for which an online service has another own locator.

    Services file a QSO under the station location set up there.  Holds if
    exactly one side is known only to them and nothing else separates the two.
    """
    return (_online_only(a.get("_source")) != _online_only(b.get("_source"))
            and not _separate_contacts({**a, "my_gridsquare": ""}, b))


def _adopt_logged_grid(existing: dict, incoming: "QSO") -> bool:
    """The own locator of the local log counts."""
    old = str(existing.get("my_gridsquare") or "").upper()
    new = (incoming.my_gridsquare or "").upper()
    if (not old or not new or old[:4] == new[:4]
            or not _online_only(existing.get("_source"))
            or _online_only(incoming._source)):
        return False
    existing["my_gridsquare"] = incoming.my_gridsquare
    return True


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
    changed = _adopt_logged_grid(existing, incoming) or changed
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
        elif _is_status_field(name) and str(current).upper() != "I":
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
    changed = _adopt_logged_grid(existing, incoming) or changed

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
            # "I" (ignore) stays until the user changes it in the logbook
            if str(current).upper() == "I" and not is_update:
                continue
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
        existing_extra = _unpack_extra(existing.get("_extra"))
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
            existing["_extra"] = _pack_extra(existing_extra)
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
