"""Launching a browser must select a regular browser, never just any chrome.exe."""

import threading
from types import SimpleNamespace

import pytest

from kite import apps
from kite.intent import open_request, parse, strip_request
from kite.windows import Halt


@pytest.mark.parametrize(
    "words",
    [
        "Come on, open Google Chrome.",
        "Kite, come on, open Google Chrome!",
        "Come on. Open Google Chrome.",
        "Okay, could you please open up Chrome for me?",
        "Would you mind launching the Chrome browser?",
        "I said open Google Chrome.",
        "Hey Kite, please go ahead and launch Google Chrome.",
        "Chrome, please.",
        "Um, open, google chrome.",
        "C’mon, pull up my Google Chrome browser.",
        "Switch over to Google Chrome, please.",
        "Hey, can you bring up Chrome?",
        "Open Google Chrome on my laptop.",
    ],
)
def test_natural_language_open(words):
    assert open_request(words) == ("chrome", "")


@pytest.mark.parametrize(
    "words",
    [
        "I watched a video in Google Chrome.",
        "Do not open Chrome.",
        "Hey Kite please don't open Google Chrome",
        "Can you tell me why Chrome is slow?",
        "Open Google Chrome and close all tabs.",
        "Type open Google Chrome",
        "Open Google Chrome --disable-security",
        "Chrome is already running.",
        "Open cmd.exe",
        "Launch chrome.exe",
        "Open a file instead of Google Chrome",
        "I'm not asking you to open Chrome",
    ],
)
def test_not_a_launch(words):
    assert open_request(words) is None


def test_lead_ins_do_not_touch_payload():
    assert strip_request("Come on, please minimize Codex.") == "minimize Codex."
    assert (
        parse('Hey, type "Come on, open Google Chrome."', [], (500, 300)).steps[0].value
        == "Come on, open Google Chrome."
    )
    assert open_request("Open Google Chrome and click Search") == ("chrome", "click Search")
    assert open_request("Open Microsoft Edge") == ("edge", "")
    assert open_request("Please launch Firefox") == ("firefox", "")
    assert open_request("Open File Explorer.") == ("explorer", "")


def test_browser_identity():
    assert apps.is_normal_browser("chrome", "chrome", "New Tab - Google Chrome")
    assert apps.is_normal_browser("chrome", "chrome", "YouTube - Google Chrome")
    assert not apps.is_normal_browser("chrome", "chrome", "YouTube")
    assert not apps.is_normal_browser("chrome", "chrome", "Gmail")
    assert not apps.is_normal_browser("chrome", "notepad", "New Tab - Google Chrome")
    assert not apps.is_normal_browser("chrome", "chrome", "Google Chrome Help Center")


@pytest.fixture
def environment(monkeypatch):
    titles = {10: "YouTube", 20: "New Tab - Google Chrome", 30: "Another - Google Chrome"}
    rows = [SimpleNamespace(hwnd=h) for h in titles]
    monkeypatch.setattr(apps.windows, "process_name", lambda _: "chrome")
    monkeypatch.setattr(apps.gui, "GetWindowText", lambda h: titles[h])
    monkeypatch.setattr(apps.gui, "GetForegroundWindow", lambda: 10)
    monkeypatch.setattr(apps.native, "valid", lambda t, *args: True)
    monkeypatch.setattr(apps.gui, "IsIconic", lambda h: False)
    return rows


def test_running_browser_beats_youtube(environment, monkeypatch):
    monkeypatch.setattr(apps.native, "listed", lambda: environment[:2])
    monkeypatch.setattr(apps, "launch", lambda key: pytest.fail("unexpected new process"))
    assert apps.find("chrome", threading.Event(), threading.Event())[1].hwnd == 20


def test_pwa_alone_starts_one_normal_window(environment, monkeypatch):
    launched = []
    monkeypatch.setattr(apps.native, "listed", lambda: environment[:2] if launched else environment[:1])
    monkeypatch.setattr(apps, "launch", lambda key: launched.append(key))
    assert apps.find("chrome", threading.Event(), threading.Event())[1].hwnd == 20
    assert launched == ["chrome"]


def test_ambiguous_profile_blocks_followup(environment, monkeypatch):
    monkeypatch.setattr(apps.native, "listed", lambda: environment)
    assert apps.find("chrome", threading.Event(), threading.Event())[1].hwnd == 20
    with pytest.raises(Halt):
        apps.find("chrome", threading.Event(), threading.Event(), "type something")


def test_interruption_prevents_launch(monkeypatch):
    stop = threading.Event()
    stop.set()
    monkeypatch.setattr(apps, "launch", lambda key: pytest.fail("action after stop"))
    with pytest.raises(InterruptedError):
        apps.find("chrome", threading.Event(), stop)
