"""The user's reported transcripts, equivalent paraphrases and bounded negative cases."""

import pytest

from kite_live import language as lang
from kite_live.engine import calc_keys, denied
from kite_live.language import Intent, parse
from kite_live.win import app_id, regular_chrome, youtube_title


@pytest.mark.parametrize(
    "text",
    [
        "Now is it, type, type it on the Codex text box.",
        "Type it in Codex.",
        "Write in the message box of Codex.",
        "Type on the Codex textbox",
        "Can you type in the Codex chat?",
        "Type a message into the Codex input field.",
        "Click the Codex text box and type.",
        "Hey Kite, type something in Code X.",
        "Write it into the text field on Codex, please.",
        "Click on the Codex message box then dictate.",
    ],
)
def test_missing_payload_requests_a_second_turn(text):
    assert parse(text) == [Intent("dictate", "codex")]


@pytest.mark.parametrize(
    "phrase",
    [
        "Click the Codex text box",
        "click on the text area in codex",
        "Place the cursor in the Codex message box",
        "Select my Codex chat",
        "Focus the message box in Codex",
        "Click, click into the Codecs typing area.",
        "Go to the Codex text field, please.",
        "Tap the Codex prompt",
        "select the message box of OpenAI Codex",
    ],
)
def test_focus_is_not_random_click(phrase):
    assert parse(phrase) == [Intent("focus", "codex")]


@pytest.mark.parametrize(
    "request_text,payload",
    [
        ("Type Hi there in the Codex text box.", "Hi there"),
        ("type hello to codex", "hello"),
        ("Please write Hello, Kite! in Codex, please.", "Hello, Kite!"),
        ("Type this into Codex: Hi there!", "Hi there!"),
        ("Type in Codex: Sorry, I arrived late.", "Sorry, I arrived late."),
        ('Type "show numbers and then click send" into Codex', "show numbers and then click send"),
        ("Type hello from Kite on the textbox of Codex.", "hello from Kite"),
        ("Type How are you? into Codex", "How are you?"),
        ("Hey Kite, enter the text A simple sentence in the Codex text box", "A simple sentence"),
        ("Write in the message box of Codex and say Hello from Kite", "Hello from Kite"),
        ("Type hello from Kite into Codex.", "hello from Kite"),
        ("Type don't press enter in the Codex text box.", "don't press enter"),
        ("Write “Click on this, then type Hello!” into Codex.", "Click on this, then type Hello!"),
    ],
)
def test_literal_in_codex(request_text, payload):
    assert parse(request_text) == [Intent("type", "codex", payload)]


@pytest.mark.parametrize(
    "text",
    [
        "Click the Codex text box and type hello",
        "Click the Codex text box, then type hello",
        "Go to the Codex message box and type hello",
        "click codex textbox then write hello",
    ],
)
def test_combined_text_flow(text):
    assert parse(text) == [Intent("focus", "codex"), Intent("type", value="hello")]


@pytest.mark.parametrize(
    "text",
    [
        "Close this current tab on Google Chrome",
        "Close this current tab in Chrome.",
        "Close the current Chrome tab.",
        "Close tab",
        "Please close the selected tab for me.",
        "Could you shut this tab on Chrome?",
        "Hey Kite, close the active tab in the Google Chrome window.",
        "Close the Google Chrome tab.",
    ],
)
def test_chrome_positive(text):
    assert parse(text) == [Intent("close_tab", "chrome")]


@pytest.mark.parametrize(
    "text",
    [
        "Close this current bar.",
        "Close this tap.",
        "Close the current tub on Google Chrome",
    ],
)
def test_chrome_ambiguous(text):
    assert parse(text) == [Intent("close_tab", "chrome", uncertain=True)]


@pytest.mark.parametrize(
    "text",
    [
        "Never close this tab.",
        "close these tabs",
        "Close all tabs",
        "Close two tabs",
        "Shut Chrome",
        "Close this window",
        "Close tab and delete my account",
        "Please don't close the current tab",
        "Don't close the current tab on Google Chrome",
        "not now",
        "I said don't minimize Codex",
        "Do not click the Send button",
        "I can't click on the window",
        "Let's go there.",
        "It's coded.",
        "Close this page? No.",
        "Do you know how to close the current tab?",
        "what happens if I click here",
        "close all chrome windows",
        "I was able to open Google Chrome",
        "Undo closing the last tab",
        "Open my unfamiliar app",
        "open chrome and delete my data",
        "close this current tab then click OK",
    ],
)
def test_never_run_a_partial_or_negative_instruction(text):
    assert all(not x.action for x in parse(text))


@pytest.mark.parametrize(
    "text,verb,app",
    [
        ("Minimize Codex.", "minimize", "codex"),
        ("I said minimize codecs.", "minimize", "codex"),
        ("Would you please minimize the Code X window for me?", "minimize", "codex"),
        ("Hey Kite, minimize this window", "minimize", ""),
        ("Can you maximize Chrome", "maximize", "chrome"),
        ("Exit fullscreen from YouTube.", "leave_full", "youtube"),
        ("Exit full screen on Youtube.", "leave_full", "youtube"),
        ("Exit YouTube full screen.", "leave_full", "youtube"),
        ("Close fullscreen mode in YouTube.", "leave_full", "youtube"),
        ("Get YouTube out of fullscreen", "leave_full", "youtube"),
        ("Open Calculator.", "open", "calculator"),
        ("Come on, open Google Chrome.", "open", "chrome"),
        ("Could you just open Chrome for me?", "open", "chrome"),
        ("Type in notepad", "dictate", "notepad"),
        ("Click the text field", "focus", ""),
        ("What do you see?", "question", ""),
        ("Why is this not working?", "question", ""),
        ("What is on monitor 2?", "question", ""),
        ("Can you hear me?", "check", ""),
        ("Show numbers", "labels", ""),
        ("Stop listening", "mute", ""),
        ("Stop.", "stop", ""),
        ("Cancel.", "cancel", ""),
        ("Confirm", "yes", ""),
        ("Yes, close it.", "yes", ""),
        ("Open a new Chrome tab", "new_tab", "chrome"),
        ("Switch to the previous tab", "tab", "chrome"),
        ("Show apps", "list", ""),
        ("Pin this app", "pin", ""),
        ("Follow screen", "follow", ""),
    ],
)
def test_primary_intent(text, verb, app):
    parsed = parse(text)
    assert len(parsed) == 1
    assert (parsed[0].verb, parsed[0].app) == (verb, app)


def test_app_identity():
    assert app_id("chatgpt", "openai.codex_xyz", "ChatGPT", "Chrome_WidgetWin_1") == "codex"
    assert app_id("chrome", "", "Codex - Google Chrome", "Chrome_WidgetWin_1") == "chrome"
    assert app_id("chatgpt", "openai.chatgpt_xyz", "ChatGPT", "Chrome_WidgetWin_1") == "chatgpt"
    assert app_id("pwsh", "", "Codex", "") == ""
    assert regular_chrome("about:blank - Google Chrome")
    assert not regular_chrome("YouTube")
    assert youtube_title("Example video - YouTube - Google Chrome")
    assert not youtube_title("How to open YouTube settings - Google Chrome")


def test_safe_calculator():
    for text in ("calculate seven plus five", "what is 7 + 5?", "compute 7+5"):
        assert calc_keys(text) == [
            "clearButton",
            "num7Button",
            "plusButton",
            "num5Button",
            "equalButton",
        ]
    assert calc_keys("2 times 4 equals") == [
        "num2Button",
        "multiplyButton",
        "num4Button",
        "equalButton",
    ]
    assert not calc_keys("23 plus 4 and send")
    assert not calc_keys("What is on monitor 2?")
    assert calc_keys("clear") == ["clearButton"]


@pytest.mark.parametrize(
    "name",
    [
        "Send message",
        "Delete",
        "Confirm purchase",
        "Click to buy",
        "Allow",
        "Submit",
        "Log out",
        "Publish now",
    ],
)
def test_sensitive_button(name):
    assert denied(name)


def test_pauses():
    assert all(
        lang.incomplete(x)
        for x in ("click", "click on the", "open Google", "scroll", "Type hello and then")
    )
    assert not lang.incomplete("click the Codex message box")
    assert not lang.incomplete("open Google Chrome")
    assert not lang.incomplete("type it in Codex")
