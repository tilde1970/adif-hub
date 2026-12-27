import datetime as dt

from adif_hub.core import wavelog_v2 as wv
from adif_hub.core.qso import QSO


def _row(i=1, when="2026-04-08 07:48:15", **kw):
    row = {"id": i, "call": "F4GYI", "qso_date": when, "band": "40m",
           "name": "STÃ‰PHANE", "qth": "Poitiers", "gridsquare": "JN06EO"}
    row.update(kw)
    return row


class FakeClient:
    def __init__(self, rows=(), fail=False):
        self.rows, self.fail, self.sent = list(rows), fail, []

    def list_qsos(self, callsign=None):
        return self.rows

    def update(self, qso_id, fields):
        if self.fail:
            raise RuntimeError("nope")
        self.sent.append((qso_id, fields))


def test_encoding_fixes_only_touch_broken_values():
    changes = wv.plan_encoding_fixes([_row()])
    assert [(c["field"], c["old"], c["new"]) for c in changes] == [
        ("name", "STÃ‰PHANE", "STÉPHANE")]


def test_hub_values_go_to_the_matching_qso_only():
    client = FakeClient([_row(1), _row(2, "2026-04-09 10:00:00")])
    qso = QSO(call="F4GYI", band="40m", qso_date=dt.date(2026, 4, 8),
              time_on=dt.time(7, 48, 40), name="Stéphane", qth="Poitiers",
              gridsquare="jn06")
    changes = wv.plan_from_hub(client, [qso])
    assert [(c["id"], c["field"], c["new"]) for c in changes] == [(1, "name", "Stéphane")]


def test_apply_sends_one_request_per_qso_and_stops_when_all_fail(tmp_path):
    changes = wv.plan_encoding_fixes([_row(i, qth="OlÃ©ro") for i in range(1, 6)])
    ok = FakeClient()
    assert wv.apply_changes(ok, changes) == (5, [])
    assert ok.sent[0] == (1, {"name": "STÉPHANE", "qth": "Oléro"})
    done, errors = wv.apply_changes(FakeClient(fail=True), changes)
    assert done == 0 and len(errors) == 4
    assert "STÃ‰PHANE" in wv.save_old_values(changes, tmp_path).read_text(encoding="utf-8")
