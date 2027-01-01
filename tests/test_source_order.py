"""Source badges appear in the same order in every row."""

import pytest

pytest.importorskip("PyQt6")

from adif_hub.gui.main_window import _sorted_sources  # noqa: E402


def test_order_is_independent_of_arrival():
    want = "WSJT-X ADIF+QLog+LoTW+eQSL+QRZ.com+Wavelog+HamQTH"
    assert _sorted_sources("WSJT-X ADIF+QLog+Wavelog+eQSL+QRZ.com+LoTW+HamQTH") == want
    assert _sorted_sources("HamQTH+QRZ.com+Wavelog+LoTW+eQSL+QLog+WSJT-X ADIF") == want


def test_sources_without_a_badge_follow():
    assert _sorted_sources("log.adi+QRZ.com") == "QRZ.com+log.adi"
    assert _sorted_sources("") == ""
