import datetime as dt

import pytest

from adif_hub.core.hub import AdifHub, _repair_encoding
from adif_hub.core.mojibake import repair
from adif_hub.core.qso import QSO


def _broken(text, times=1):
    for _ in range(times):
        text = "".join(
            bytes([b]).decode("cp1252", errors="ignore") or chr(b)
            for b in text.encode("utf-8"))
    return text


@pytest.mark.parametrize("text", [
    "STÉPHANE", "Jürgen Groß", "Óscar Sá", "Miloš", "Thurzó Györ",
    "Łódź", "Владимир", "Γιώργος", "O’Brien – Köln",
])
@pytest.mark.parametrize("times", [1, 2, 3])
def test_repairs(text, times):
    assert repair(_broken(text, times)) == text


@pytest.mark.parametrize("text", [
    "Stéphane", "JOSÉ", "SÃO PAULO", "NOÉ’s shack", "«JOSÉ»", "25 °C",
    "Ærø", "Владимир", "Uni Ã",
])
def test_leaves_correct_text_alone(text):
    assert repair(text) == text


def test_truncated_value_keeps_the_rest():
    assert repair("UniÃ³n EspaÃ") == "Unión EspaÃ"


def test_hub_repairs_all_text_fields():
    q = QSO(call="F4GYI", name=_broken("Stéphane"), extra={"name_intl": _broken("Stéphane", 2)})
    _repair_encoding(q)
    assert q.name == q.extra["name_intl"] == "Stéphane"
