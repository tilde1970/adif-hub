"""Submodes of the ADIF 3.1.8 Mode enumeration (https://adif.org/318/)."""

from __future__ import annotations

_SUBMODES: dict[str, str] = {
    "CHIP":
        "CHIP64,CHIP128",
    "CW":
        "PCW",
    "DIGITALVOICE":
        "C4FM,DMR,DSTAR,FREEDV,M17",
    "DOMINO":
        "DOM-M,DOM4,DOM5,DOM8,DOM11,DOM16,DOM22,DOM44,DOM88,DOMINOEX,"
        "DOMINOF",
    "DYNAMIC":
        "FREEDATA,VARA HF,VARA SATELLITE,VARA FM 1200,VARA FM 9600",
    "FSK":
        "SCAMP_FAST,SCAMP_SLOW,SCAMP_VSLOW",
    "HELL":
        "FMHELL,FSKH105,FSKH245,FSKHELL,HELL80,HELLX5,HELLX9,HFSK,PSKHELL,"
        "SLOWHELL",
    "ISCAT":
        "ISCAT-A,ISCAT-B",
    "JT4":
        "JT4A,JT4B,JT4C,JT4D,JT4E,JT4F,JT4G",
    "JT65":
        "JT65A,JT65B,JT65B2,JT65C,JT65C2",
    "JT9":
        "JT9-1,JT9-2,JT9-5,JT9-10,JT9-30,JT9A,JT9B,JT9C,JT9D,JT9E,JT9E FAST,"
        "JT9F,JT9F FAST,JT9G,JT9G FAST,JT9H,JT9H FAST",
    "MFSK":
        "FSQCALL,FST4,FST4W,FT2,FT4,JS8,JTMS,JTTY,MFSK4,MFSK8,MFSK11,MFSK16,"
        "MFSK22,MFSK31,MFSK32,MFSK64,MFSK64L,MFSK128,MFSK128L,Q65",
    "MTONE":
        "SCAMP_OO,SCAMP_OO_SLW",
    "OFDM":
        "RIBBIT_PIX,RIBBIT_SMS",
    "OLIVIA":
        "OLIVIA 4/125,OLIVIA 4/250,OLIVIA 8/250,OLIVIA 8/500,OLIVIA 16/500,"
        "OLIVIA 16/1000,OLIVIA 32/1000",
    "OPERA":
        "OPERA-BEACON,OPERA-QSO",
    "PAC":
        "PAC2,PAC3,PAC4",
    "PAX":
        "PAX2",
    "PSK":
        "8PSK125,8PSK125F,8PSK125FL,8PSK250,8PSK250F,8PSK250FL,8PSK500,"
        "8PSK500F,8PSK1000,8PSK1000F,8PSK1200F,FSK31,PSK10,PSK31,PSK63,"
        "PSK63F,PSK63RC10,PSK63RC20,PSK63RC32,PSK63RC4,PSK63RC5,PSK125,"
        "PSK125RC10,PSK125RC12,PSK125RC16,PSK125RC4,PSK125RC5,PSK250,"
        "PSK250RC2,PSK250RC3,PSK250RC5,PSK250RC6,PSK250RC7,PSK500,PSK500RC2,"
        "PSK500RC3,PSK500RC4,PSK800RC2,PSK1000,PSK1000RC2,PSKAM10,PSKAM31,"
        "PSKAM50,PSKFEC31,QPSK31,QPSK63,QPSK125,QPSK250,QPSK500,SIM31",
    "QRA64":
        "QRA64A,QRA64B,QRA64C,QRA64D,QRA64E",
    "ROS":
        "ROS-EME,ROS-HF,ROS-MF",
    "RTTY":
        "ASCI",
    "SSB":
        "LSB,USB",
    "THOR":
        "THOR-M,THOR4,THOR5,THOR8,THOR11,THOR16,THOR22,THOR25X4,THOR50X1,"
        "THOR50X2,THOR100",
    "THRB":
        "THRBX,THRBX1,THRBX2,THRBX4,THROB1,THROB2,THROB4",
    "TOR":
        "AMTORFEC,GTOR,NAVTEX,SITORB",
}

# submode → mode
PARENT_MODE: dict[str, str] = {
    sub: mode for mode, subs in _SUBMODES.items() for sub in subs.split(",")}

# The hub keeps these submodes as the mode: operators and services call such a
# contact "FT4" or "VARA HF".  ADIF output writes mode + submode again.
# FSQCALL is listed as "FSQ", the name the hub uses for it.
MFSK_SUBMODES = frozenset(_SUBMODES["MFSK"].split(",")) - {"FSQCALL"}
DYNAMIC_SUBMODES = frozenset(_SUBMODES["DYNAMIC"].split(","))
HUB_MODES = MFSK_SUBMODES | DYNAMIC_SUBMODES


def to_hub(mode: str, submode: str) -> tuple[str, str]:
    """(mode, submode) as the hub stores them; other pairs are unchanged."""
    upper, sub = mode.upper(), submode.upper()
    if sub in HUB_MODES and upper == PARENT_MODE[sub]:
        return sub, ""
    if upper == "MFSK" and sub == "FSQCALL":
        return "FSQ", ""
    if upper in PARENT_MODE and upper not in HUB_MODES and upper != "FSQCALL":
        return PARENT_MODE[upper], upper    # e.g. USB, PSK31, C4FM
    return mode, submode


def to_adif(mode: str, submode: str) -> tuple[str, str]:
    """(mode, submode) as ADIF wants them."""
    upper = mode.upper()
    if upper in HUB_MODES:
        return PARENT_MODE[upper], upper
    if upper == "FSQ":
        return "MFSK", "FSQCALL"
    return mode, submode


def tracking_mode(mode: str) -> str:
    """Mode as used in the keys of what was already uploaded.

    DYNAMIC contacts were stored under that name before; the keys stay valid.
    """
    return "DYNAMIC" if mode.upper() in DYNAMIC_SUBMODES else mode
