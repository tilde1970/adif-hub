"""File dialogs that also show hidden folders such as ``~/.local``.

Log files of WSJT-X and others live there, and native dialogs hide them.
"""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import QDir
from PyQt6.QtWidgets import QFileDialog, QWidget

ADIF_FILTER = "ADIF-Dateien (*.adi *.adif);;Alle Dateien (*)"


def build(parent: QWidget | None, title: str, start: str,
          mode: str = "open", name_filter: str = ADIF_FILTER) -> QFileDialog:
    """Return the dialog for *mode* "open", "save" or "dir".

    *start* may use ``~``; a file that does not exist yet opens its folder.
    """
    dialog = QFileDialog(parent, title)
    # The native dialog ignores the Hidden filter.
    dialog.setOption(QFileDialog.Option.DontUseNativeDialog)
    if mode == "dir":
        dialog.setFileMode(QFileDialog.FileMode.Directory)
    else:
        dialog.setNameFilter(name_filter)
        if mode == "save":
            dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        else:
            dialog.setFileMode(QFileDialog.FileMode.ExistingFile)
    dialog.setFilter(dialog.filter() | QDir.Filter.Hidden)

    path = Path(start).expanduser() if start else Path.home()
    if path.is_dir():
        dialog.setDirectory(str(path))
    else:
        dialog.setDirectory(str(path.parent if path.parent.is_dir() else Path.home()))
        if mode == "save" or path.is_file():
            dialog.selectFile(path.name)
    return dialog


def ask_path(parent: QWidget | None, title: str, start: str = "",
             mode: str = "open", name_filter: str = ADIF_FILTER) -> str:
    """Show the dialog and return the chosen path, or "" if cancelled."""
    dialog = build(parent, title, start, mode, name_filter)
    if not dialog.exec():
        return ""
    return dialog.selectedFiles()[0]
