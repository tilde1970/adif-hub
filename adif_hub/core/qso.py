"""QSO data model — canonical in-memory representation of a contact.

Covers all standard ADIF 3.1.4 fields plus common logger extensions.
Unknown fields are stored in `extra`.
"""

from __future__ import annotations

from dataclasses import dataclass, field, fields
from datetime import date, time, datetime

from .adif_modes import to_adif, to_hub


# Attribute name (same as QLog's column) → official ADIF field name.
# ADIF has no Wavelog status, so that one is an application field.
ADIF_NAMES = {"qsl_rdate": "qslrdate", "qsl_sdate": "qslsdate",
              "wavelog_qso_upload_status": "app_wavelog_qso_upload_status"}

def upload_key(qso: "QSO") -> str:
    """Identifies a QSO in upload queues.

    Must be the same before and after the QSO was stored as ADIF, which
    writes FT4 & Co. as MFSK + submode and drops fractions of a second.
    """
    mode = to_hub(qso.mode or "", qso.submode or "")[0].upper()
    return "|".join((str(qso.call or "").upper(), str(qso.qso_date or ""),
                     str(qso.time_on or "")[:8], str(qso.band or "").upper(), mode))


@dataclass
class QSO:
    """Single amateur radio contact, ADIF 3.1.4 field names (lower-case)."""

    # --- Core ---
    call: str = ""
    band: str = ""
    mode: str = ""
    submode: str = ""
    freq: float | None = None        # MHz
    freq_rx: float | None = None     # MHz (split)
    band_rx: str = ""
    qso_date: date | None = None
    time_on: time | None = None
    time_off: time | None = None
    qso_date_off: date | None = None

    # --- Signal reports ---
    rst_sent: str = ""
    rst_rcvd: str = ""

    # --- Station info ---
    operator: str = ""
    station_callsign: str = ""
    owner_callsign: str = ""
    tx_pwr: str = ""
    rx_pwr: str = ""
    rig: str = ""
    ant_path: str = ""
    ant_az: str = ""
    ant_el: str = ""

    # --- My station ---
    my_gridsquare: str = ""
    my_gridsquare_ext: str = ""
    my_city: str = ""
    my_cnty: str = ""
    my_country: str = ""
    my_cq_zone: str = ""    # ADIF: MY_CQ_ZONE (= cqz for my station)
    my_dxcc: str = ""
    my_iota: str = ""
    my_iota_island_id: str = ""
    my_itu_zone: str = ""   # ADIF: MY_ITU_ZONE
    my_lat: str = ""
    my_lon: str = ""
    my_name: str = ""
    my_postal_code: str = ""
    my_rig: str = ""
    my_sig: str = ""
    my_sig_info: str = ""
    my_sota_ref: str = ""
    my_state: str = ""
    my_street: str = ""
    my_usaca_counties: str = ""
    my_vucc_grids: str = ""
    my_arrl_sect: str = ""
    my_wwff_ref: str = ""
    my_pota_ref: str = ""
    my_altitude: str = ""
    my_fists: str = ""

    # --- DX station info ---
    name: str = ""
    qth: str = ""
    gridsquare: str = ""
    gridsquare_ext: str = ""
    lat: str = ""
    lon: str = ""
    altitude: str = ""
    address: str = ""
    email: str = ""
    web: str = ""
    age: str = ""
    pfx: str = ""
    state: str = ""
    cnty: str = ""
    cnty_alt: str = ""
    region: str = ""
    ve_prov: str = ""
    arrl_sect: str = ""
    dxcc: str = ""
    country: str = ""
    cont: str = ""
    cqz: str = ""
    ituz: str = ""
    iota: str = ""
    iota_island_id: str = ""
    distance: str = ""

    # --- Propagation / mode details ---
    prop_mode: str = ""
    sat_name: str = ""
    sat_mode: str = ""
    ms_shower: str = ""
    max_bursts: str = ""
    nr_bursts: str = ""
    nr_pings: str = ""

    # --- QSL ---
    qsl_sent: str = ""
    qsl_rcvd: str = ""
    qsl_sent_via: str = ""
    qsl_rcvd_via: str = ""
    qsl_via: str = ""
    qsl_sdate: str = ""
    qsl_rdate: str = ""
    qslmsg: str = ""
    qslmsg_rcvd: str = ""
    lotw_qsl_sent: str = ""
    lotw_qsl_rcvd: str = ""
    lotw_qslsdate: str = ""
    lotw_qslrdate: str = ""
    eqsl_qsl_sent: str = ""
    eqsl_qsl_rcvd: str = ""
    eqsl_qslsdate: str = ""
    eqsl_qslrdate: str = ""
    eqsl_ag: str = ""
    dcl_qsl_sent: str = ""
    dcl_qsl_rcvd: str = ""
    dcl_qslsdate: str = ""
    dcl_qslrdate: str = ""

    # --- Upload status ---
    clublog_qso_upload_status: str = ""
    clublog_qso_upload_date: str = ""
    hrdlog_qso_upload_status: str = ""
    hrdlog_qso_upload_date: str = ""
    qrzcom_qso_upload_status: str = ""
    qrzcom_qso_upload_date: str = ""
    qrzcom_qso_download_status: str = ""
    qrzcom_qso_download_date: str = ""
    hamqth_qso_upload_status: str = ""
    hamqth_qso_upload_date: str = ""
    wavelog_qso_upload_status: str = ""

    # --- Contest ---
    contest_id: str = ""
    srx: str = ""
    stx: str = ""
    srx_string: str = ""
    stx_string: str = ""
    check: str = ""        # contest check
    precedence: str = ""
    class_: str = ""       # 'class' is a Python keyword → stored as class_

    # --- Awards / misc ---
    credit_submitted: str = ""
    credit_granted: str = ""
    award_submitted: str = ""
    award_granted: str = ""
    sota_ref: str = ""
    wwff_ref: str = ""
    pota_ref: str = ""
    sig: str = ""
    sig_info: str = ""
    darc_dok: str = ""
    fists: str = ""
    fists_cc: str = ""
    skcc: str = ""
    ten_ten: str = ""
    uksmg: str = ""
    usaca_counties: str = ""
    vucc_grids: str = ""
    swl: str = ""
    silent_key: str = ""
    force_init: str = ""
    public_key: str = ""
    eq_call: str = ""
    contacted_op: str = ""
    guest_op: str = ""
    qso_complete: str = ""
    qso_random: str = ""

    # --- Indices ---
    a_index: str = ""
    k_index: str = ""
    sfi: str = ""

    # --- Logging comment ---
    comment: str = ""
    notes: str = ""

    # --- App-specific ---
    app_lotw_mygrid: str = ""

    # --- Internal / meta (not ADIF fields) ---
    _source: str = field(default="", repr=False, compare=False)
    _live: bool = field(default=True, repr=False, compare=False)
    # True when this QSO is an edit/update to an existing record (e.g. QLog
    # field enrichment).  Causes _merge_into to prefer the incoming value over
    # the existing one for all non-identity fields.
    #: Re-read of a source log the store already knows: only add missing QSOs,
    #: never modify existing records (old log values must not overwrite them).
    _catchup: bool = field(default=False, repr=False, compare=False)
    _from_update: bool = field(default=False, repr=False, compare=False)
    # Primary key of the corresponding row in QsoStore (None for unsaved QSOs)
    _db_id: int | None = field(default=None, repr=False, compare=False)
    # The record as the logbook had it before an edit (to follow a changed call)
    _previous: "QSO | None" = field(default=None, repr=False, compare=False)
    # The logbook's own id of the record, to recognise it after a restart
    _origin: str = field(default="", repr=False, compare=False)
    # Number of times this record was merged from additional sources (0 = seen once)
    _merged: int = field(default=0, repr=False, compare=False)

    # All non-standard / unknown fields
    extra: dict[str, str] = field(default_factory=dict, repr=False, compare=False)

    # ------------------------------------------------------------------

    @property
    def datetime_on(self) -> datetime | None:
        if self.qso_date and self.time_on:
            return datetime.combine(self.qso_date, self.time_on)
        return None

    @property
    def qrz_qsl_rcvd(self) -> str:
        """Confirmed at QRZ.com: "Y", "N" or "" if QRZ.com has not said.

        ADIF has no field for it; QRZ.com sends APP_QRZLOG_STATUS.
        """
        status = self.extra.get("app_qrzlog_status", "").upper()
        return {"C": "Y", "N": "N"}.get(status, "")

    @property
    def adif_fields(self) -> dict[str, str]:
        """All non-empty fields as {adif_name: value}."""
        result: dict[str, str] = {}
        for f in fields(self):
            if f.name.startswith("_") or f.name == "extra":
                continue
            val = getattr(self, f.name)
            if val is None or val == "":
                continue
            # Map class_ back to 'class' for ADIF output
            adif_name = "class" if f.name == "class_" else f.name
            if isinstance(val, date) and not isinstance(val, datetime):
                result[adif_name] = val.strftime("%Y%m%d")
            elif isinstance(val, time):
                result[adif_name] = val.strftime("%H%M%S")
            elif isinstance(val, float):
                result[adif_name] = f"{val:.6f}".rstrip("0").rstrip(".")
            else:
                result[adif_name] = str(val)
        result.update(self.extra)
        for internal, official in ADIF_NAMES.items():
            if internal in result:
                result[official] = result.pop(internal)
        mode, submode = to_adif(result.get("mode", ""), result.get("submode", ""))
        if mode:
            result["mode"] = mode
        if submode:
            result["submode"] = submode
        return result

    def __str__(self) -> str:
        dt = self.datetime_on.strftime("%Y-%m-%d %H:%M") if self.datetime_on else "?"
        return f"<QSO {dt} {self.call} {self.band} {self.mode}>"
