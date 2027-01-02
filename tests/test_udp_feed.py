"""'Via UDP senden' also sends stored QSOs."""
import datetime as dt
import socket

from adif_hub.core.hub import AdifHub
from adif_hub.core.qso import QSO
from adif_hub.outputs.udp_feed import UdpFeedOutput


def test_stored_qso_is_sent_on_request_only(tmp_path):
    server = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    server.bind(("127.0.0.1", 0))
    server.settimeout(2)
    out = UdpFeedOutput(AdifHub(db_path=tmp_path / "q.db"),
                        [server.getsockname()])
    qso = QSO(call="DL1AAA", qso_date=dt.date(2026, 1, 1), time_on=dt.time(1, 0),
              band="20m", mode="FT8")
    qso._live = False
    try:
        out.handle(qso)             # the automatic feed skips history
        assert out.send(qso)
        assert b"DL1AAA" in server.recv(4096)
        server.settimeout(0.2)
        try:
            server.recv(4096)
            raise AssertionError("sent twice")
        except TimeoutError:
            pass
    finally:
        out.close()
        server.close()
