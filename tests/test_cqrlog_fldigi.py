"""CQRLOG's real columns; FLdigi's real logbook."""
import datetime as dt
from decimal import Decimal

from adif_hub.sources import fldigi
from adif_hub.sources.cqrlog import _row_to_qso


def test_cqrlog_row():
    q = _row_to_qso({
        "id_cqrlog_main": 7, "qsodate": dt.date(2026, 3, 14), "time_on": "07:42",
        "callsign": "DL1AAA", "band": "20M", "mode": "FT8",
        "freq": Decimal("14.0740"), "loc": "JN58", "my_loc": "JO41",
        "waz": 14, "itu": 0, "adif": 230, "pwr": "50", "satellite": "",
        "qsl_s": "SB", "qsl_r": "Q", "lotw_qsls": "Y", "lotw_qslr": "L",
        "eqsl_qsl_sent": "", "eqsl_qsl_rcvd": "E"})
    assert (q.time_on, q.freq) == (dt.time(7, 42), 14.074)
    assert (q.gridsquare, q.my_gridsquare, q.tx_pwr) == ("JN58", "JO41", "50")
    assert (q.cqz, q.ituz, q.dxcc) == ("14", "", "230")
    assert (q.qsl_sent, q.qsl_rcvd) == ("R", "Y")
    assert (q.lotw_qsl_sent, q.lotw_qsl_rcvd, q.eqsl_qsl_rcvd) == ("Y", "Y", "Y")


def test_fldigi_path(tmp_path):
    assert fldigi.log_path("") == fldigi._DEFAULT_LOG
    assert fldigi.log_path(fldigi._OLD_DEFAULT) in (
        fldigi._DEFAULT_LOG, fldigi.Path(fldigi._OLD_DEFAULT).expanduser())
    assert fldigi.log_path(str(tmp_path / "x.adi")) == tmp_path / "x.adi"
