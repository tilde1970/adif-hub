"""Write a contest log in Cabrillo 3.0.

Format: https://wwrof.org/cabrillo/cabrillo-v3-header/ and
https://wwrof.org/cabrillo/cabrillo-qso-data/

What is exchanged differs from contest to contest, so the caller says what was
sent and where the received part is to be found.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass

from .qso import QSO

# Where the received exchange comes from
FROM_LOG = "log"            # SRX_STRING, else SRX
RECEIVED = {
    FROM_LOG: "Austausch aus dem Log (SRX)",
    "cqz": "CQ-Zone",
    "ituz": "ITU-Zone",
    "grid": "Locator (4 Stellen)",
    "state": "State / Provinz",
    "dok": "DOK",
    "none": "nichts",
}


@dataclass(frozen=True)
class Preset:
    sent: str = ""              # template, see sent_exchange()
    received: str = FROM_LOG
    rst: bool = True


# CONTEST name → what is usually exchanged.  Any other name can be typed in.
PRESETS = {
    "CQ-WW-CW": Preset("14", "cqz"),
    "CQ-WW-SSB": Preset("14", "cqz"),
    "CQ-WW-RTTY": Preset("14", "cqz"),
    "CQ-WPX-CW": Preset("#"),
    "CQ-WPX-SSB": Preset("#"),
    "CQ-WPX-RTTY": Preset("#"),
    "WAG": Preset("#"),
    "IARU-HF": Preset("28", "ituz"),
    "WW-DIGI": Preset("{grid}", "grid", rst=False),
}

_HF = {"160M": (1800, 2000), "80M": (3500, 4000), "60M": (5250, 5450),
       "40M": (7000, 7300), "30M": (10100, 10150), "20M": (14000, 14350),
       "17M": (18068, 18168), "15M": (21000, 21450), "12M": (24890, 24990),
       "10M": (28000, 29700)}
# band → (value in a QSO line, value of CATEGORY-BAND)
_VHF = {"6M": ("50", "6M"), "4M": ("70", "4M"), "2M": ("144", "2M"),
        "1.25M": ("222", "222"), "70CM": ("432", "432"),
        "33CM": ("902", "902"), "23CM": ("1.2G", "1.2G"),
        "13CM": ("2.3G", "2.3G"), "9CM": ("3.4G", "3.4G"),
        "6CM": ("5.7G", "5.7G"), "3CM": ("10G", "10G"),
        "1.25CM": ("24G", "24G")}
_UMLAUTS = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae",
                          "Ö": "Oe", "Ü": "Ue", "ß": "ss"})


def _ascii(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.translate(_UMLAUTS))
    return " ".join(text.encode("ascii", "ignore").decode().split())


def frequency(qso: QSO) -> str:
    """The frequency column: kHz on short wave, the band above; "" if unknown."""
    band = (qso.band or "").upper()
    if band in _VHF:
        return _VHF[band][0]
    if band not in _HF:
        return ""
    low, high = _HF[band]
    khz = round(float(qso.freq or 0) * 1000)
    return str(khz if low <= khz <= high else low)


def mode(qso: QSO) -> str:
    name = (qso.mode or "").upper()
    if name == "CW":
        return "CW"
    if name in ("SSB", "USB", "LSB", "PH", "AM"):
        return "PH"
    if name == "FM":
        return "FM"
    return "RY" if name == "RTTY" else "DG"


def sent_exchange(template: str, qso: QSO, number: int) -> str:
    """*template* with "#" for the serial number and "{grid}" for the own
    locator; empty takes what the log has (STX_STRING, else STX).

    A logged serial number wins over the running *number*.
    """
    if not template.strip():
        return _ascii(qso.stx_string or qso.stx)
    serial = str(qso.stx or "").strip() or str(number)
    serial = serial.zfill(3) if serial.isdigit() else serial
    return _ascii(template.replace("#", serial)
                  .replace("{grid}", (qso.my_gridsquare or "")[:4].upper()))


def received_exchange(source: str, qso: QSO) -> str:
    if source == FROM_LOG:
        value = qso.srx_string or qso.srx
    elif source == "grid":
        value = (qso.gridsquare or "")[:4].upper()
    elif source == "dok":
        value = qso.extra.get("darc_dok") or qso.srx_string
    else:
        value = getattr(qso, source, "")
    return _ascii(str(value or "")).replace(" ", "")


def categories(qsos: list[QSO]) -> tuple[str, str]:
    """(CATEGORY-BAND, CATEGORY-MODE) that fit the QSOs."""
    bands = {(q.band or "").upper() for q in qsos}
    band = "ALL"
    if len(bands) == 1:
        one = bands.pop()
        if one in _VHF:
            band = _VHF[one][1]
        elif one in _HF:
            band = one
    modes = {mode(q) for q in qsos}
    names = {"CW": "CW", "PH": "SSB", "FM": "FM", "RY": "RTTY", "DG": "DIGI"}
    return band, names[modes.pop()] if len(modes) == 1 else "MIXED"


def build(qsos: list[QSO], header: list[tuple[str, str]], *, callsign: str,
          sent: str = "", received: str = FROM_LOG,
          rst: bool = True) -> tuple[str, list[str]]:
    """The log as text, and what is missing in it.

    A missing value is written as "?" so that the columns stay in place.
    QSOs without call, date, time or a usable band are left out.
    """
    problems: list[str] = []
    usable = []
    for qso in qsos:
        if qso.call and qso.qso_date and qso.time_on and frequency(qso):
            usable.append(qso)
        else:
            problems.append(f"{qso.call or '(ohne Rufzeichen)'}: ohne Datum, "
                            "Zeit, Rufzeichen oder Band, ausgelassen")
    usable.sort(key=lambda q: (q.qso_date, q.time_on))

    lines = ["START-OF-LOG: 3.0"]
    for tag, value in header:
        # ADDRESS and SOAPBOX repeat the tag line by line
        lines += [f"{tag}: {_ascii(part)}"
                  for part in str(value).splitlines() if _ascii(part)]
    for number, qso in enumerate(usable, 1):
        missing = []

        def column(value: str, what: str) -> str:
            if not value:
                missing.append(what)
            return value or "?"

        default = "59" if mode(qso) in ("PH", "FM") else "599"
        parts = [f"{frequency(qso):>5}", mode(qso), f"{qso.qso_date:%Y-%m-%d}",
                 f"{qso.time_on:%H%M}", f"{callsign.upper():<13}"]
        if rst:
            parts.append(f"{_ascii(qso.rst_sent) or default:<3}")
        if sent.strip() or qso.stx_string or qso.stx:
            parts.append(f"{column(sent_exchange(sent, qso, number), 'gesendeter Austausch'):<6}")
        elif received != "none":
            parts.append(f"{column('', 'gesendeter Austausch'):<6}")
        parts.append(f"{qso.call.upper():<13}")
        if rst:
            parts.append(f"{_ascii(qso.rst_rcvd) or default:<3}")
        if received != "none":
            parts.append(column(received_exchange(received, qso),
                                "empfangener Austausch"))
        lines.append("QSO: " + " ".join(parts).rstrip())
        if missing:
            problems.append(f"{qso.call} {qso.time_on:%H%M}: "
                            f"{', '.join(missing)} fehlt")
    lines.append("END-OF-LOG:")
    return "\n".join(lines) + "\n", problems
