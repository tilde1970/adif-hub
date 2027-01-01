"""Source badges appear in the same order in every row."""

import pytest

pytest.importorskip("PyQt6")

from adif_hub.core.qso import QSO  # noqa: E402
from adif_hub.gui.main_window import _badge_sources, _sorted_sources  # noqa: E402


def test_order_is_independent_of_arrival():
    want = "WSJT-X ADIF+QLog+LoTW+eQSL+QRZ.com+Wavelog+HamQTH"
    assert _sorted_sources("WSJT-X ADIF+QLog+Wavelog+eQSL+QRZ.com+LoTW+HamQTH") == want
    assert _sorted_sources("HamQTH+QRZ.com+Wavelog+LoTW+eQSL+QLog+WSJT-X ADIF") == want


def test_sources_without_a_badge_follow():
    assert _sorted_sources("log.adi+QRZ.com") == "QRZ.com+log.adi"
    assert _sorted_sources("") == ""


def test_badges_show_uploads_not_confirmations():
    qso = QSO(call="DL1AAA", _source="QLog", eqsl_qsl_sent="Y",
              hrdlog_qso_upload_status="Y", clublog_qso_upload_status="M",
              qrzcom_qso_upload_status="N")
    assert _badge_sources(qso) == "QLog+eQSL+HRDLog+Club Log"


def test_confirmation_alone_is_no_upload_except_lotw():
    eqsl = QSO(call="DL1AAA", _source="QRZ.com+eQSL", eqsl_qsl_rcvd="Y")
    assert _badge_sources(eqsl) == "QRZ.com"
    lotw = QSO(call="DL1AAA", _source="QLog", lotw_qsl_rcvd="Y")
    assert _badge_sources(lotw) == "QLog+LoTW"
