"""Launch Kite once per Windows session. Child processes never construct Qt windows."""

import multiprocessing
import os
import sys

from .paths import DATA, private_env


def main(draft=""):
    private_env()
    from PySide6.QtCore import QLockFile, Qt
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtNetwork import QLocalServer, QLocalSocket
    from PySide6.QtWidgets import QApplication

    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName("Kite Live")
    app.setQuitOnLastWindowClosed(False)
    lock = QLockFile(str(DATA / "session.lock"))
    lock.setStaleLockTime(0)
    channel = "KiteLiveDesktop-" + os.environ.get("USERNAME", "local")
    if not lock.tryLock(150):
        client = QLocalSocket()
        client.connectToServer(channel)
        client.waitForConnected(800)
        client.disconnectFromServer()
        return 0
    from .design import STYLE
    from .window import Panel

    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    panel = Panel(draft)
    server = QLocalServer()
    server.setSocketOptions(QLocalServer.UserAccessOption)

    def wake():
        while server.hasPendingConnections():
            sock = server.nextPendingConnection()
            sock.disconnectFromServer()
            sock.deleteLater()
        panel.expand()

    server.newConnection.connect(wake)
    server.listen(channel)
    app.aboutToQuit.connect(panel.session.close)
    panel.start()
    try:
        return app.exec()
    finally:
        panel.session.close()
        server.close()
        lock.unlock()


if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
