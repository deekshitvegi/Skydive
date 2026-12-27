import multiprocessing
import os
import sys


def main():
    # Limit native math pools before importing any speech or image models.
    os.environ["OPENBLAS_NUM_THREADS"] = "1"
    os.environ["OMP_NUM_THREADS"] = "2"
    os.environ["HF_HUB_OFFLINE"] = "1"
    import ctypes

    import win32gui
    from PySide6.QtCore import QLockFile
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
        hwnd = win32gui.FindWindow(None, "Kite Live")
        if hwnd:
            win32gui.ShowWindow(hwnd, 9)
            try:
                win32gui.SetForegroundWindow(hwnd)
            except Exception:
                win32gui.FlashWindow(hwnd, True)
        return 0
    from .app import Live

    win = Live()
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
