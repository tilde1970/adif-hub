"""Light/dark design switch.

"system" keeps whatever the desktop provides.  "light" and "dark" use the
Fusion style with an own palette, so that they look the same everywhere.
"""

from __future__ import annotations

from PyQt6.QtGui import QColor, QPalette
from PyQt6.QtWidgets import QApplication

THEMES = {"system": "&System", "light": "&Hell", "dark": "&Dunkel"}

#            window     text       base       alt base   button     highlight
_COLORS = {
    "light": ("#efefef", "#1a1a1a", "#ffffff", "#f7f7f7", "#efefef", "#2a6fb0"),
    "dark":  ("#303030", "#e0e0e0", "#2a2a2a", "#343434", "#404040", "#2a6fb0"),
}

_system: tuple[str, QPalette] | None = None   # style and palette at start


def _palette(theme: str) -> QPalette:
    window, text, base, alternate, button, highlight = _COLORS[theme]
    role = QPalette.ColorRole
    palette = QPalette(QColor(button), QColor(window))  # derives the shades
    for name, color in (
            (role.Window, window), (role.WindowText, text), (role.Base, base),
            (role.AlternateBase, alternate), (role.Text, text),
            (role.Button, button), (role.ButtonText, text),
            (role.ToolTipBase, base), (role.ToolTipText, text),
            (role.Highlight, highlight), (role.HighlightedText, "#ffffff"),
            (role.PlaceholderText, "#888888"),
            (role.Link, "#4a9eff" if theme == "dark" else "#1a5fb4")):
        palette.setColor(name, QColor(color))
    for name in (role.WindowText, role.Text, role.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, name, QColor("#888888"))
    return palette


def apply(theme: str) -> None:
    """Switch the running application to *theme* (unknown names: system)."""
    global _system
    app = QApplication.instance()
    if theme not in _COLORS:
        if _system is not None:
            app.setStyle(_system[0])
            app.setPalette(_system[1])
        return
    if _system is None:
        _system = (app.style().name(), QPalette(app.palette()))
    app.setStyle("Fusion")
    app.setPalette(_palette(theme))
