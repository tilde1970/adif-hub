"""Ansicht → Nur ohne Bestätigung."""

import pytest

pytest.importorskip("PyQt6")

from adif_hub.core.qso import QSO  # noqa: E402
from adif_hub.gui.main_window import _is_confirmed  # noqa: E402


@pytest.mark.parametrize("fields,confirmed", [
    ({}, False),
    ({"lotw_qsl_sent": "Y", "eqsl_qsl_rcvd": "N", "qsl_rcvd": "R"}, False),
    ({"lotw_qsl_rcvd": "Y"}, True),
    ({"lotw_qsl_rcvd": "V"}, True),
    ({"eqsl_qsl_rcvd": "Y"}, True),
    ({"qsl_rcvd": "Y"}, True),
    ({"extra": {"app_qrzlog_status": "C"}}, True),
])
def test_any_confirmation_counts(fields, confirmed):
    assert _is_confirmed(QSO(call="DL1AAA", **fields)) is confirmed
