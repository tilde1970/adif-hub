import datetime as dt
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication, QDialogButtonBox  # noqa: E402

from adif_hub.core.qso import QSO  # noqa: E402
from adif_hub.gui.merge_dialog import MergeDialog  # noqa: E402


def test_merge_of_different_calls_defaults_to_cancel():
    app = QApplication.instance() or QApplication([])  # noqa: F841

    def qso(call):
        return QSO(call=call, qso_date=dt.date(2026, 1, 1), time_on=dt.time(1, 0),
                   band="20m", mode="FT8")

    dialog = MergeDialog(qso("DL1AAA"), qso("DL2BBB"))
    buttons = dialog.findChild(QDialogButtonBox)
    assert buttons.button(QDialogButtonBox.StandardButton.Cancel).isDefault()
    ok = buttons.button(QDialogButtonBox.StandardButton.Ok)
    assert not ok.isDefault() and not ok.autoDefault()
