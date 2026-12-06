"""Application entry point for the desktop interface."""

from __future__ import annotations

import sys
from collections.abc import Sequence

from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QMessageBox

from controller_fix.devices.xinput import XInputError, XInputUnavailableError
from controller_fix.gui.main_window import MainWindow
from controller_fix.utils.logging import setup_logging

_SERVER_NAME = "ThonyControllerFix"


def _activate_existing_instance() -> bool:
    socket = QLocalSocket()
    socket.connectToServer(_SERVER_NAME)
    if not socket.waitForConnected(300):
        return False
    socket.write(b"show")
    socket.waitForBytesWritten(300)
    socket.disconnectFromServer()
    return True


def _serve_activations(server: QLocalServer, window: MainWindow) -> None:
    while server.hasPendingConnections():
        connection = server.nextPendingConnection()
        if connection is not None:
            connection.waitForReadyRead(100)
            window._show_window()  # single-instance activation
            connection.disconnectFromServer()


def main(argv: Sequence[str] | None = None) -> int:
    arguments = list(argv if argv is not None else sys.argv[1:])
    background = "--background" in arguments
    app = QApplication([sys.argv[0]])
    app.setApplicationName("Thony Controller Fix")
    app.setOrganizationName("ThonyControllerFix")
    app.setStyle("Fusion")
    app.setQuitOnLastWindowClosed(False)
    setup_logging()

    if _activate_existing_instance():
        return 0

    QLocalServer.removeServer(_SERVER_NAME)
    server = QLocalServer()
    server.listen(_SERVER_NAME)

    try:
        window = MainWindow(background=background)
    except (XInputUnavailableError, XInputError) as exc:
        QMessageBox.critical(None, "XInput unavailable", str(exc))
        return 1

    server.newConnection.connect(lambda: _serve_activations(server, window))
    if not background:
        window.show()
    return app.exec()
