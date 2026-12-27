"""Optional, offline speech regression using TTS in memory and no microphone or desktop input."""

import os

import numpy as np
import pytest
import soxr

from kite.inference import ROOT
from kite.speech import Ear, MicArray, Segmenter
from kite.window_intent import WindowCommand, explicit_action, parse_window

pytestmark = [
    pytest.mark.models,
    pytest.mark.skipif(os.environ.get("KITE_TEST_SPEECH") != "1", reason="Needs the local speech models"),
]
CASES = [
    ("Minimize Codex.", WindowCommand("minimize", "Codex")),
    ("I said minimize Codex.", WindowCommand("minimize", "Codex")),
    ("Exit fullscreen from YouTube.", WindowCommand("fullscreen", "YouTube")),
    ("Let's go there.", None),
    ("It's coded.", None),
    ("Minimize this window.", WindowCommand("minimize")),
    ("Minimize the Codex window.", WindowCommand("minimize", "Codex")),
    ("Exit full screen on YouTube.", WindowCommand("fullscreen", "YouTube")),
    ("Minimize codecs.", WindowCommand("minimize", "Codex")),
]


@pytest.fixture(scope="module")
def recognizer():
    assert any((ROOT / d / "model.bin").exists() for d in ("whisper-turbo", "whisper")), (
        "Run Setup.cmd first."
    )
    ear = Ear()
    ear.load()
    return ear


@pytest.mark.parametrize("case", ["clean", "noise", "quiet"])
def test_array_commands_without_live_devices(recognizer, case):
    from kite.replies import LocalVoice, NativeVoice

    idx = ["clean", "noise", "quiet"].index(case)
    if idx == 2:
        voice = LocalVoice()
    else:
        voice = NativeVoice()
        choices = voice.voice.GetVoices()
        english = [v for v in choices if v.GetAttribute("Language").lower().split(";")[0].endswith("09")]
        if len(english) <= idx:
            pytest.skip("This Windows installation lacks a second English voice")
        voice.voice.Voice = english[idx]

    utterances = []
    for phrase, _ in CASES:
        audio, sr = next(voice.chunks(phrase))
        utterances.append(np.zeros(round(0.96 * 48000), dtype=np.float32))
        utterances.append(soxr.resample(audio, sr, 48000) * 0.55)
    utterances.append(np.zeros(48000, dtype=np.float32))
    stream = np.concatenate(utterances)
    if case == "noise":
        stream += np.random.default_rng(1338).normal(0, 0.0025, len(stream)).astype("float32")
    elif case == "quiet":
        stream *= 0.05

    segmenter = Segmenter(48000, 670)
    mixer = MicArray()
    actual = []
    for off in range(0, len(stream), 960):
        block = stream[off : off + 960]
        channels = np.zeros((960, 4), dtype="float32")
        channels[: len(block), idx] = block
        for event, _, clip in segmenter.push(mixer.mono(channels, segmenter.active)):
            if event != "final":
                continue
            result = recognizer.transcribe(clip)
            action = parse_window(result.text)
            if action:
                assert result.certain, result.text
            else:
                assert not explicit_action(result.text), result.text
            actual.append(action)
    assert actual == [expected for _, expected in CASES]
