import multiprocessing
import os
import sys


def main(previous_answer=None, draft=""):
    # Limit native math pools before importing any speech or image models.
    os.environ["OPENBLAS_NUM_THREADS"] = "1"
    os.environ["OMP_NUM_THREADS"] = "2"
    os.environ["HF_HUB_OFFLINE"] = "1"
    import ctypes

    import win32gui
    import win32process
    from PySide6.QtCore import QLockFile
    from PySide6.QtNetwork import QLocalServer, QLocalSocket
    from PySide6.QtWidgets import QApplication, QMessageBox

    from .inference import ROOT

    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Kite.Live")
    app = QApplication(sys.argv)
    app.setApplicationName("Kite Live")
    app.setStyle("Fusion")
    app.setQuitOnLastWindowClosed(False)
    ROOT.mkdir(exist_ok=True)
    lock = QLockFile(str(ROOT / "session.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(100):
        info = lock.getLockInfo()
        if not info:
            return 1
        pid = info[0]
        client = QLocalSocket()
        client.connectToServer(f"Kite.Live.Show.{pid}")
        if client.waitForConnected(400):
            client.disconnectFromServer()
            return 0
        # Pre-IPC releases may have tooltips and pop-ups with the same title.
        matches = []

        def find(h, unused):
            if (
                win32process.GetWindowThreadProcessId(h)[1] == pid
                and win32gui.GetClassName(h).endswith("QWindowIcon")
                and win32gui.GetWindowText(h) == "Kite Live"
            ):
                matches.append(h)

        win32gui.EnumWindows(find, None)
        hwnd = matches[0] if matches else 0
        if hwnd:
            win32gui.ShowWindow(hwnd, 9)
            try:
                win32gui.SetForegroundWindow(hwnd)
            except Exception:
                win32gui.FlashWindow(hwnd, True)
        return 0
    from .app import Live

    win = Live()
    if draft:
        win.entry.setText(draft)
    if previous_answer:
        win.set_state("Previous answer", previous_answer)
    wake = QLocalServer(app)
    wake.setSocketOptions(QLocalServer.UserAccessOption)

    def restore():
        while wake.hasPendingConnections():
            client = wake.nextPendingConnection()
            client.close()
            client.deleteLater()
        win.restore()

    wake.newConnection.connect(restore)
    wake.listen(f"Kite.Live.Show.{os.getpid()}")
    win.show()
    app.aboutToQuit.connect(win.shutdown)

    def report(kind, exc, tb):
        if os.environ.get("KITE_DEBUG"):
            import traceback

            traceback.print_exception(kind, exc, tb)
        win.stop_all()
        QMessageBox.warning(
            win, "Kite stopped", "An unexpected error stopped the session. " + kind.__name__
        )

    sys.excepthook = report
    return app.exec()


if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
