"""Portable QSOs must not be uploaded under the home station location."""
import datetime as dt
import time

from adif_hub.core.hub import AdifHub
from adif_hub.core.qso import QSO
from adif_hub.core.station import Site, select_site
from adif_hub.outputs import lotw_upload
from adif_hub.outputs.lotw_upload import LotwUploadOutput
from adif_hub.outputs.wavelog import WavelogOutput

HOME = Site("Zuhause", "DL4YM", "JO41CT")
PORTABLE = Site("Urlaub", "DL4YM/P", "JO33AA")


def _qso(call="DL1AAA", own="DL4YM", grid="JO41CT"):
    q = QSO(call=call, qso_date=dt.date(2026, 1, 1), time_on=dt.time(1, 0),
            band="20m", mode="FT8", station_callsign=own, my_gridsquare=grid)
    q._live = True
    return q


def _wait(cond):
    end = time.monotonic() + 8
    while not cond() and time.monotonic() < end:
        time.sleep(0.02)
    return cond()


def test_select_site():
    sites = [HOME, PORTABLE]
    assert select_site(_qso(), sites, "Zuhause") == "Zuhause"
    assert select_site(_qso(own="", grid=""), sites, "Zuhause") == "Zuhause"
    assert select_site(_qso(grid="JO41"), sites, "Zuhause") == "Zuhause"
    assert select_site(_qso(own="DL4YM/P", grid="JO33"), sites, "Zuhause") == "Urlaub"
    assert select_site(_qso(own="DL4YM/P", grid="JN58"), sites, "Zuhause") is None
    assert select_site(_qso(grid="JN58"), sites, "Zuhause") is None
    # nothing to compare with: plain calls as before, "/" is held back
    assert select_site(_qso(), [], "Zuhause") == "Zuhause"
    assert select_site(_qso(own="DL4YM/P"), [], "Zuhause") is None


def test_lotw_uses_matching_location_or_holds(tmp_path):
    data = tmp_path / "station_data"
    data.write_text(
        "<StationDataFile>" + "".join(
            f'<StationData name="{s.ident}"><CALL>{s.call}</CALL>'
            f"<GRIDSQUARE>{s.grid}</GRIDSQUARE></StationData>"
            for s in (HOME, PORTABLE)) + "</StationDataFile>")
    out = LotwUploadOutput(AdifHub(db_path=tmp_path / "q.db"), "Zuhause",
                           batch_timeout_s=0.05)
    out.station_data = data
    sent = []
    out._run_tqsl = lambda qsos, loc: sent.append((loc, qsos[0].call)) or (0, "", 0)

    out.handle(_qso("DL1AAA"))
    out.handle(_qso("DL2BBB", "DL4YM/P", "JO33AA"))
    out.handle(_qso("DL3CCC", "DL4YM/P", "JN58AA"))
    assert _wait(lambda: len(sent) == 2 and out.waiting()
                 and out.waiting()[-1][1].startswith("Abgelehnt: "))
    assert sent == [("Zuhause", "DL1AAA"), ("Urlaub", "DL2BBB")]
    assert [q.call for q, _ in out.waiting()] == ["DL3CCC"]

    done = []
    out.upload_now([_qso("DL4DDD", "DL4YM/P", "JN58AA")],
                   lambda ok, msg: done.append((ok, msg)))
    assert _wait(lambda: done)
    assert done[0][0] is False and "nicht übertragen" in done[0][1]
    assert len(sent) == 2


def test_wavelog_uses_matching_profile_or_holds(tmp_path, monkeypatch):
    monkeypatch.setattr("adif_hub.outputs.wavelog._STATE_DIR", tmp_path)
    out = WavelogOutput(AdifHub(db_path=tmp_path / "q.db"), "http://x", "k",
                        station_profile_id=1, upload_delay=0)
    out._fetch_sites = lambda: [Site("1", "DL4YM", "JO41CT"),
                                Site("2", "DL4YM/P", "JO33AA")]
    sent = []
    out._post = lambda qso, station: sent.append((station, qso.call)) or "ok"

    out.handle(_qso("DL1AAA"))
    out.handle(_qso("DL2BBB", "DL4YM/P", "JO33AA"))
    out.handle(_qso("DL3CCC", "DL4YM/P", "JN58AA"))
    assert _wait(lambda: len(sent) == 2 and out.waiting())
    assert sent == [("1", "DL1AAA"), ("2", "DL2BBB")]
    assert [q.call for q, _ in out.waiting()] == ["DL3CCC"]
    assert not out._is_uploaded(_qso("DL3CCC", "DL4YM/P", "JN58AA"))


def test_unreadable_profiles_hold_instead_of_guessing(tmp_path, monkeypatch):
    monkeypatch.setattr("adif_hub.outputs.wavelog._STATE_DIR", tmp_path)
    out = WavelogOutput(AdifHub(db_path=tmp_path / "q.db"), "http://x", "k",
                        station_profile_id=1, upload_delay=0)
    out._fetch_sites = lambda: None
    sent = []
    out._post = lambda qso, station: sent.append((station, qso.call)) or "ok"

    out.handle(_qso("DL1AAA", "DL4YM/P", "JO33AA"))
    out.handle(_qso("DL2BBB", "", ""))
    assert _wait(lambda: sent and out.waiting())
    assert sent == [("1", "DL2BBB")]
    assert not any(r.startswith("Abgelehnt") for _, r in out.waiting())


def test_unreadable_tqsl_locations_hold(tmp_path):
    out = lotw_upload.LotwUploadOutput(AdifHub(db_path=tmp_path / "q.db"), "Zuhause")
    out.station_data = tmp_path / "station_data"
    out.station_data.write_text("<half")
    groups, unplaced = out._by_location([_qso("DL1AAA", "DL4YM/P", "JO33AA")])
    assert not groups and not unplaced[0][1].startswith("Abgelehnt")


def test_tqsl_locator_rule():
    assert select_site(_qso(grid="JO41CT12"), [HOME], "Zuhause") == "Zuhause"
    assert select_site(_qso(grid="JO41CT12"), [HOME], "Zuhause", tqsl=True) is None
    assert select_site(_qso(grid="JO41"), [HOME], "Zuhause", tqsl=True) == "Zuhause"
    short = [Site("Kurz", "DL4YM", "JO41")]
    assert select_site(_qso(grid="JO41CT"), short, "Kurz", tqsl=True) is None
