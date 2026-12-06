"""GUI smoke test: builds the window and runs one event-loop cycle offscreen."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from controller_fix.devices.xinput import XInputError, XInputUnavailableError
from controller_fix.gui.main_window import MainWindow


def test_main_window_builds_and_processes_events() -> None:
    app = QApplication.instance()
    if not isinstance(app, QApplication):
        app = QApplication([])
    try:
        window = MainWindow()
    except (XInputUnavailableError, XInputError) as exc:
        pytest.skip(str(exc))
    window.show()
    QTimer.singleShot(250, app.quit)
    app.exec()
    window.close()
