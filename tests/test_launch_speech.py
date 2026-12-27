"""Opt-in English command replay. No live mic, audio output, window capture or launched apps."""

import os

import numpy as np
import pytest
import soxr

from kite.intent import open_request
from kite.speech import Ear, MicArray, Segmenter
from kite.utterance import vocabulary

pytestmark = [
    pytest.mark.models,
    pytest.mark.skipif(os.environ.get("KITE_TEST_SPEECH") != "1", reason="Uses the local English models"),
]


@pytest.fixture(scope="module")
def recognizer():
    ear = Ear()
    ear.load()
    ear.terms = vocabulary("youtube")
    return ear


@pytest.mark.parametrize("voice_name", ["native", "piper"])
@pytest.mark.parametrize("hold", [False, True])
def test_browser_launch_from_speech(recognizer, voice_name, hold):
    from kite.replies import LocalVoice, NativeVoice

    if voice_name == "piper":
        voice = LocalVoice()
    else:
        voice = NativeVoice()
        english = [
            v
            for v in voice.voice.GetVoices()
            if v.GetAttribute("Language").lower().split(";")[0].endswith("09")
        ]
        if not english:
            pytest.skip("A native English voice is not installed")
        voice.voice.Voice = english[0]
    seg = Segmenter(48000, 670)
    mic = MicArray()
    for words, expected in [
        ("Come on, open Google Chrome.", "chrome"),
        ("Could you please open up Chrome for me?", "chrome"),
        ("Don't open Chrome.", None),
        ("I watched a video in Google Chrome.", None),
    ]:
        x, sr = next(voice.chunks(words))
        raw = soxr.resample(x, sr, 48000) * 0.55
        stream = np.pad(raw, (24000, 48000))
        events = []
        for i in range(0, len(stream), 960):
            piece = stream[i : i + 960]
            audio = np.zeros((len(piece), 4), dtype="float32")
            audio[:, 2] = piece
            key = hold and 17280 <= i < 24000 + len(raw)
            events += seg.push(mic.mono(audio, seg.active), held=key, hold_only=hold)
        samples = [s for event, _, s in events if event == "final"]
        assert len(samples) == 1, words
        result = recognizer.transcribe(samples[0])
        direct = open_request(result.text)
        assert (direct[0] if direct else None) == expected, (words, result.text)
