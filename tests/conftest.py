import sys

import pytest


def pytest_addoption(parser):
    parser.addoption(
        "--desktop",
        action="store_true",
        help="Exercise a new disposable Windows app and browser profile.",
    )
    parser.addoption(
        "--models", action="store_true", help="Run local inference against generated test speech."
    )
    parser.addoption(
        "--microphone",
        action="store_true",
        help="Open the Windows input device and discard its samples. No audio is saved.",
    )


def pytest_collection_modifyitems(config, items):
    for case in items:
        for mark in ("desktop", "models", "microphone"):
            if mark in case.keywords and not config.getoption("--" + mark):
                case.add_marker(pytest.mark.skip(reason="Opt in with --" + mark))


@pytest.fixture(scope="session")
def qt():
    if sys.platform != "win32":
        pytest.skip("Kite's desktop is Windows only")
    from PySide6.QtWidgets import QApplication

    from kite_live.design import STYLE

    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    return app


@pytest.fixture
def independent_input(monkeypatch):
    """The person can move their mouse during UIA calls. Fail on our own input."""
    from kite_live import input as native_input
    from kite_live import win

    actual = native_input.emit

    def forbidden(*args, **kwargs):
        pytest.fail("Kite attempted to move or click the system pointer")

    def keys_only(*events):
        if any(e.kind != 1 for e in events):
            forbidden()
        return actual(*events)

    monkeypatch.setattr(win.api, "SetCursorPos", forbidden)
    monkeypatch.setattr(native_input, "system_click", forbidden)
    monkeypatch.setattr(native_input, "emit", keys_only)
