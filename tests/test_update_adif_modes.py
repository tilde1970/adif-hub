"""The generator for the ADIF mode table."""

import pytest

from adif_hub.core import adif_modes, store_maintenance
from adif_hub.core.store import QsoStore
from tools import update_adif_modes as tool
from tests.test_vara_mode import _qso


def _spec(modes):
    rows = "".join(f"<tr><td>{s}</td><td>{m}</td><td></td></tr>"
                   for m, subs in modes.items() for s in subs)
    return ('<table id="Enumeration_Submode"><tr><th>Submode</th><th>Mode</th></tr>'
            f"{rows}</table><table><tr><td>x</td><td>y</td></tr></table>")


def _current():
    return {m: s.split(",") for m, s in adif_modes._SUBMODES.items()}


def test_generated_block_matches_the_module():
    source = tool.TARGET.read_text(encoding="utf-8")
    version = adif_modes.ADIF_VERSION.replace(".", "")
    modes = tool.parse_submodes(_spec(_current()))
    assert modes == _current()
    assert tool.replace_block(source, tool.render(version, modes)) == source


def test_latest_version():
    assert tool.latest_version('<a href="316/ADIF_316.htm">'
                               '<a href="318/ADIF_318.htm">') == "318"


@pytest.mark.parametrize("modes", [
    {"MFSK": ["FT4"]},                                  # far too few
    {**_current(), "X": ['A"; import os #']},           # not a mode name
])
def test_unreadable_specification_is_refused(modes):
    with pytest.raises(ValueError):
        tool.parse_submodes(_spec(modes))


def test_new_table_is_applied_to_stored_qsos(monkeypatch, tmp_path):
    path = tmp_path / "q.db"
    store = QsoStore(path)
    store.insert_or_merge(_qso("NEWMODE"))
    store.close()

    monkeypatch.setitem(adif_modes.PARENT_MODE, "NEWMODE", "PSK")
    store = QsoStore(path)                      # same version: untouched
    assert store.get_all()[0].mode == "NEWMODE"
    store.close()

    monkeypatch.setattr(store_maintenance, "ADIF_VERSION", "9.9.9")
    row = QsoStore(path).get_all()[0]
    assert (row.mode, row.submode) == ("PSK", "NEWMODE")
