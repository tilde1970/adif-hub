from adif_hub.core.qso import QSO
from adif_hub.gui.window_database import _live_only


def test_counts_only_qsos_no_source_can_deliver_again():
    sources = ["WSJT-X", "MSHV+peer_sync", "WSJT-X+WSJT-X ADIF",
               "WSJT-X+QLog", "QRZ.com", ""]
    assert _live_only([QSO(call="DL1AAA", _source=s) for s in sources]) == 2
