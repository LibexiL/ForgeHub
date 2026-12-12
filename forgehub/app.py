"""Entry point."""

from __future__ import annotations

import argparse
import getpass
import hashlib
import sys

from PySide6.QtCore import QTimer
from PySide6.QtGui import QFont
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication

from . import __version__
from .config import Settings
from .hub import Hub
from .system import is_frozen, set_start_with_windows
from .ui import theme
from .ui.main_window import MainWindow


def _server_name() -> str:
    return "ForgeHub-" + hashlib.sha1(getpass.getuser().encode()).hexdigest()[:10]


def _already_running() -> bool:
    """If ForgeHub is already open, ask it to show its window and return True."""
    sock = QLocalSocket()
    sock.connectToServer(_server_name())
    if sock.waitForConnected(300):
        sock.write(b"show")
        sock.flush()
        sock.waitForBytesWritten(300)
        sock.disconnectFromServer()
        return True
    return False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ForgeHub")
    parser.add_argument("--tray", action="store_true", help="start hidden in the system tray")
    parser.add_argument("--updated", action="store_true", help=argparse.SUPPRESS)
    args, qt_args = parser.parse_known_args(argv if argv is not None else sys.argv[1:])

    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("LibexiL.ForgeHub")
        except Exception:
            pass

    app = QApplication([sys.argv[0], *qt_args])
    app.setApplicationName("ForgeHub")
    app.setApplicationVersion(__version__)
    app.setQuitOnLastWindowClosed(False)
    app.setStyle("Fusion")
    if sys.platform == "win32":
        app.setFont(QFont("Segoe UI", 10))
    app.setStyleSheet(theme.stylesheet())
    app.setWindowIcon(theme.hub_icon())

    if _already_running():
        return 0
    server = QLocalServer()
    QLocalServer.removeServer(_server_name())
    server.listen(_server_name())

    settings = Settings.load()
    if is_frozen():
        try:  # keeps the startup entry pointing at wherever ForgeHub lives now
            set_start_with_windows(settings.start_with_windows)
        except OSError:
            pass

    hub = Hub(settings)
    win = MainWindow(hub)

    def on_connection():
        conn = server.nextPendingConnection()
        if conn:
            conn.readyRead.connect(lambda: (conn.readAll(), win.bring_to_front()))
    server.newConnection.connect(on_connection)

    hidden = args.tray and settings.start_minimized and win.tray is not None
    if not hidden:
        win.show()
    if args.updated:
        QTimer.singleShot(1500, lambda: win.show_notification("ForgeHub updated", f"You're now on v{__version__}."))
    QTimer.singleShot(400, hub.check)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
