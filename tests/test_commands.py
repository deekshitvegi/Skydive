import json

import pytest

from kite.access import target_at
from kite.intent import (
    Node,
    Plan,
    Step,
    calculator_sequence,
    continuation,
    is_question,
    match_node,
    parse,
    split,
)
from kite.planner import from_json
from kite.windows import Halt

NODES = [
    Node("Project title", "field", (10, 12, 140, 48), "title"),
    Node("Notes", "field", (10, 60, 140, 99), "notes"),
    Node("Blue", "button", (10, 120, 60, 160), "blue"),
    Node("Green", "button", (70, 120, 120, 160), "green"),
]
SIZE = (200, 180)


def test_multi_step():
    result = parse('Click project title, type "a, b and click c" then click Green', NODES, SIZE)
    assert [s.kind for s in result.steps] == ["click", "type", "click"]
    assert result.steps[1].value == "a, b and click c"
    assert result.steps[0].node.uid == "title"
    assert not result.review


def test_compound_voice():
    assert split("Click the search bar. Then type dog.") == ["Click the search bar", "type dog"]
    assert len(parse("Click on the notes field and type testing.", NODES, SIZE).steps) == 2
    assert continuation("Click on the")
    assert not continuation("Click the Blue button")
    assert is_question("What is in this window?")


def test_label_precedence():
    assert match_node("the green button", NODES).uid == "green"
    duplicate = Node("Green", "button", (11, 161, 111, 175), "green2")
    with pytest.raises(Halt):
        match_node("Green", NODES + [duplicate])
    assert parse("click number two", NODES, SIZE, NODES).steps[0].node.uid == "notes"
    assert target_at([(n, None) for n in NODES], (40, 133))[0].uid == "blue"


def test_bad_number_and_missing_target():
    with pytest.raises(Halt):
        parse("click number 19", NODES, SIZE, NODES)
    assert parse("Click green then click something missing", NODES, SIZE) is None


@pytest.mark.parametrize(
    "q", ["Click Delete", "Click Pay now", "Sign in", "Click the password field", "Do not click green"]
)
def test_unsupported(q):
    with pytest.raises(Halt):
        parse(q, NODES, SIZE)


@pytest.mark.parametrize(
    "s",
    [
        Step("shell"),
        Step("type", "bad\ninput"),
        Step("key", "win"),
        Step("scroll", "bottom"),
        Step("type", "x" * 351),
        Step("click"),
    ],
)
def test_bad_steps(s):
    with pytest.raises(Halt):
        Plan([s]).check()


def test_model_does_not_choose_own_execution_policy():
    proposal = from_json(json.dumps({"steps": [{"click": 2}, {"type": "yes"}]}), NODES)
    assert proposal.review
    for action in [
        {"execute": "hello"},
        {"type": "\n"},
        {"click": -1},
        {"click": True},
        {"click": 0},
        {"key": "enter"},
    ]:
        with pytest.raises(Halt):
            from_json(json.dumps({"steps": [action]}), NODES)


def test_calculator_mapping():
    ids = [
        "num7Button",
        "plusButton",
        "num5Button",
        "equalButton",
        "clearButton",
        "multiplyButton",
        "num9Button",
    ]
    keys = [Node(uid, "button", (1, 1, 9, 9), uid) for uid in ids]
    assert [
        s.node.uid
        for s in calculator_sequence(
            "click seven then click plus then click five then click equals", keys
        ).steps
    ] == ids[:4]
    assert [s.node.uid for s in calculator_sequence("Calculate 7 plus 5", keys).steps] == [ids[4]] + ids[
        :4
    ]
    assert calculator_sequence("Calculate 7 plus 5", []) is None
    assert calculator_sequence("Open calculator", keys) is None


@pytest.mark.parametrize(
    "phrase",
    [
        "Open calculator.",
        "Calculator",
        "Could you open the calculator?",
        "Open calculator, please.",
        "Kite, launch Windows Calculator",
        "Please open up my calculator for me",
        "Open the Calculator app on my laptop.",
        "Can you please open calculator?",
        "open calc",
        "Start Calculator",
    ],
)
def test_open_without_window(phrase):
    from kite.intent import open_request

    assert open_request(phrase) == ("calculator", "")


def test_open_follow_up():
    from kite.intent import open_request

    assert open_request("Open calculator then calculate 7 plus 5") == ("calculator", "calculate 7 plus 5")
    assert open_request("Open Notepad and type hello") == ("notepad", "type hello")
    for text in (
        "Do not open calculator",
        "Open calculus",
        "What is calculator?",
        "Open calculator and send a message",
        "Open cmd",
        "Open calendar",
    ):
        assert not open_request(text)


def test_screen_result_answer_uses_no_model():
    from kite.planner import direct_answer

    app = [Node("Display is 48", "label", (0, 0, 100, 100), "CalculatorResults")]
    assert direct_answer("What is the result on the display?", app) == "Display is 48"
    assert direct_answer("How did I get that result?", app) == ""
    assert direct_answer("What is on the display?", []) == ""


@pytest.mark.parametrize("phrase", ["Click, green.", "Click. Green.", "Click: Green", "Click Green."])
def test_preserve_direct_route_with_spoken_punctuation(phrase):
    assert parse(phrase, NODES, SIZE).steps[0].node.label == "Green"


def test_literal_commas_remain():
    assert parse('Type, "Yes, click, here."', NODES, SIZE).steps[0].value == "Yes, click, here."
