"""Launch Kite once per Windows session. Child processes never construct Qt windows."""

import multiprocessing
import os
import sys

from .paths import DATA, private_env


def main(draft=""):
    private_env()
    from PySide6.QtCore import QDir, QLockFile, Qt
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
    mini = "--mini" in sys.argv[1:]
    # Keep separate checkouts from competing for the microphone or hotkeys.
    shared = QLockFile(QDir.temp().filePath(channel + ".lock"))
    shared.setStaleLockTime(0)
    if not shared.tryLock(100) or not lock.tryLock(150):
        client = QLocalSocket()
        client.connectToServer(channel)
        if client.waitForConnected(800):
            client.write(b"mini" if mini else b"show")
            client.waitForBytesWritten(300)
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
            if not sock.bytesAvailable():
                sock.waitForReadyRead(100)
            command = bytes(sock.read(8))
            sock.disconnectFromServer()
            sock.deleteLater()
            if command == b"mini":
                if not panel.compact_mode:
                    panel.compact()
            else:
                panel.expand()

    server.newConnection.connect(wake)
    server.listen(channel)
    app.aboutToQuit.connect(panel.session.close)
    panel.start(mini)
    try:
        return app.exec()
    finally:
        panel.session.close()
        server.close()
        lock.unlock()
        shared.unlock()


if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
