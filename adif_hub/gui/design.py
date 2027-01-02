"""Colours of the window, derived from the palette so that light and dark fit."""

from __future__ import annotations

from PyQt6.QtGui import QColor, QPalette
from PyQt6.QtWidgets import QApplication

BLUE, GREEN = "#2a7ab8", "#2e8b57"

_BANDS = {
    "160m": "#5d4e8c", "80m": "#6b4fa3", "60m": "#8a52b3", "40m": "#7a52b3",
    "30m": "#3f5fb5", "20m": "#2a7ab8", "17m": "#1f7f96", "15m": "#b03a6a",
    "12m": "#a8433f", "10m": "#c2571a", "6m": "#8a7a1f", "2m": "#1f8a70",
    "70cm": "#3d7d54",
}
_MODES = {"FT8": GREEN, "FT4": "#3a7d44", "CW": "#a66b00", "SSB": "#5566aa",
          "FM": "#7d5a9e", "RTTY": "#8a5a3a"}


def band_color(band: str) -> str:
    return _BANDS.get(band.lower(), "#5a6b7b")


def mode_color(mode: str) -> str:
    return _MODES.get(mode.upper(), "#5a6b7b")


def mix(a: QColor, b: QColor, share: float) -> str:
    """*a* with a *share* of *b* in it."""
    return QColor(*(round(x + (y - x) * share) for x, y in (
        (a.red(), b.red()), (a.green(), b.green()),
        (a.blue(), b.blue())))).name()


def colors() -> dict[str, str]:
    palette = QApplication.palette()
    role = QPalette.ColorRole
    window = palette.color(role.Window)
    base = palette.color(role.Base)
    text = palette.color(role.WindowText)
    dark = window.lightness() < 128
    card = mix(window, text, 0.05) if dark else base.name()
    return {
        "card": card, "text": text.name(),
        "muted": mix(window, text, 0.55),
        "line": mix(QColor(card), text, 0.12),
        "stripe": mix(QColor(card), text, 0.03),
    }
