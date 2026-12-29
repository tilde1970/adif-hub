import functools
import threading

from adif_hub.core.hub import AdifHub
from adif_hub.core.qso import QSO


def test_stop_skips_only_rereadable_history(tmp_path):
    hub = AdifHub(tmp_path / "q.db")
    hub.start()
    busy, release = threading.Event(), threading.Event()
    hub._queue.put(functools.partial(lambda: (busy.set(), release.wait(5))))
    assert busy.wait(5)

    history = QSO(call="DL1OLD", band="20m", mode="FT8", _catchup=True)
    other = QSO(call="DL1NEW", band="20m", mode="FT8")
    for qso in (history, other):
        qso.qso_date = __import__("datetime").date(2026, 1, 1)
        hub.post(qso)

    stopper = threading.Thread(target=hub.stop)
    stopper.start()
    while not hub._stopping:
        pass
    release.set()
    stopper.join(10)
    assert [q.call for q in hub.store.get_all()] == ["DL1NEW"]
