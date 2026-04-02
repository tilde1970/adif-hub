"""QSO data model — canonical in-memory representation of a contact."""

from __future__ import annotations

import re
from dataclasses import dataclass, field, fields
from datetime import date, time, datetime
from typing import Any


# ADIF field names that map to typed attributes; all others go into `extra`.
_DATE_FIELDS = {"qso_date", "qso_date_off"}
_TIME_FIELDS = {"time_on", "time_off"}
_INT_FIELDS = {"rst_sent", "rst_rcvd", "freq_rx"}
_FLOAT_FIELDS = {"freq"}


@dataclass
class QSO:
    """Represents a single amateur radio contact.

    Core fields follow the ADIF 3.x field names (lower-case).
    Any non-standard or unknown fields are stored in `extra`.
    """

    # Mandatory / most common fields
    call: str = ""
    band: str = ""
    mode: str = ""
    freq: float | None = None          # MHz
    qso_date: date | None = None
    time_on: time | None = None
    time_off: time | None = None
    rst_sent: str = ""
    rst_rcvd: str = ""
    gridsquare: str = ""
    name: str = ""
    qth: str = ""
    comment: str = ""
    notes: str = ""
    tx_pwr: str = ""
    operator: str = ""
    station_callsign: str = ""
    my_gridsquare: str = ""
    dxcc: str = ""
    country: str = ""
    cont: str = ""
    cqz: str = ""
    ituz: str = ""
    prop_mode: str = ""
    sat_name: str = ""
    sat_mode: str = ""
    submode: str = ""
    contest_id: str = ""
    srx: str = ""
    stx: str = ""
    srx_string: str = ""
    stx_string: str = ""
    lotw_qsl_sent: str = ""
    lotw_qsl_rcvd: str = ""
    eqsl_qsl_sent: str = ""
    eqsl_qsl_rcvd: str = ""
    qsl_sent: str = ""
    qsl_rcvd: str = ""
    app_lotw_mygrid: str = ""

    # Source tag injected by the hub (not an ADIF field)
    _source: str = field(default="", repr=False, compare=False)
    # False during bulk/history imports — suppresses tray notifications
    _live: bool = field(default=True, repr=False, compare=False)

    # Catch-all for any fields not listed above
    extra: dict[str, str] = field(default_factory=dict, repr=False, compare=False)

    # ------------------------------------------------------------------
    # Convenience helpers
    # ------------------------------------------------------------------

    @property
    def datetime_on(self) -> datetime | None:
        if self.qso_date and self.time_on:
            return datetime.combine(self.qso_date, self.time_on)
        return None

    @property
    def adif_fields(self) -> dict[str, str]:
        """Return all non-empty fields as a flat {name: value} dict (ADIF names)."""
        result: dict[str, str] = {}
        for f in fields(self):
            if f.name.startswith("_") or f.name == "extra":
                continue
            val = getattr(self, f.name)
            if val is None or val == "" or val == {}:
                continue
            if isinstance(val, date):
                result[f.name] = val.strftime("%Y%m%d")
            elif isinstance(val, time):
                result[f.name] = val.strftime("%H%M%S")
            elif isinstance(val, float):
                result[f.name] = f"{val:.6g}"
            else:
                result[f.name] = str(val)
        result.update(self.extra)
        return result

    def __str__(self) -> str:
        dt = self.datetime_on.strftime("%Y-%m-%d %H:%M") if self.datetime_on else "?"
        return f"<QSO {dt} {self.call} {self.band} {self.mode}>"
