import numpy as np
import pytest
import sounddevice as sd

from kite.replies import Echo
from kite.speech import MicArray, Segmenter, microphone, open_input


@pytest.mark.parametrize("count", [1, 2, 4])
def test_use_the_native_layout(monkeypatch, count):
    info = dict(default_samplerate=48000, max_input_channels=count, hostapi=0, name="Built-in microphone")
    monkeypatch.setattr(sd, "query_devices", lambda *a, **kw: info)

    def check(**kw):
        if kw["channels"] != count:
            raise sd.PortAudioError("Unsupported channel count")

    monkeypatch.setattr(sd, "check_input_settings", check)
    assert microphone(9) == (9, 48000, count, "Built-in microphone")


def test_same_device_mixer_fallback(monkeypatch):
    info = dict(default_samplerate=48000, max_input_channels=4, hostapi=0, name="Mic")
    monkeypatch.setattr(sd, "query_devices", lambda *a, **kw: info)
    monkeypatch.setattr(sd, "query_hostapis", lambda *a, **kw: dict(name="Windows WASAPI"))
    monkeypatch.setattr(sd, "check_input_settings", lambda **kw: None)

    def fake(**kw):
        if not kw.get("extra_settings"):
            raise sd.PortAudioError("Unsupported format")
        return kw

    monkeypatch.setattr(sd, "InputStream", fake)
    stream, rate, count, _ = open_input(9)
    assert stream["device"] == 9 and rate == 48000 and count == 1


def test_stable_channel():
    x = np.zeros((960, 4), dtype=np.float32)
    x[:, 2] = 0.04
    mixer = MicArray()
    assert np.all(mixer.mono(x, False) == x[:, 2])
    x[:, 1] = 0.92
    assert np.all(mixer.mono(x, True) == x[:, 2])
    assert np.all(mixer.mono(x, False) == x[:, 1])


def test_echo_filter_rejects_matching_output_only():
    e = Echo()
    rng = np.random.default_rng(99)
    output = rng.normal(0, 0.24, size=960).astype("float32")
    e.push(output, 48000)
    assert not e.filter(output * 0.4, 48000).any()
    for _ in range(4):
        e.filter(np.zeros_like(output), 48000)
    e.hold = 0
    voice = rng.normal(0, 0.22, size=960).astype("float32")
    np.testing.assert_array_equal(e.filter(voice, 48000), voice)
    e.spoken = "Ready to listen."
    assert e.repeated("ready to listen")
    assert not e.repeated("stop listening")


def test_two_turns_include_the_start_of_speech_without_restarting():
    segment = Segmenter(16000, 450)

    class Simple:
        def process_samples(self, block):
            return float(block[0] > 0.01)

    segment.vad = Simple()

    def data(value, n):
        return np.full(n * 512, value, dtype=np.float32)

    events = segment.push(
        np.concatenate([data(0, 15), data(0.1, 25), data(0, 16), data(0.1, 19), data(0, 17)])
    )
    assert [x[1] for x in events if x[0] == "final"] == [1, 2]
    assert [np.sum(x[2] > 0.02) for x in events if x[0] == "final"] == [25 * 512, 19 * 512]


def test_no_commands_for_silence():
    seg = Segmenter(48000)
    assert not seg.push(np.zeros(4 * 48000, dtype=np.float32))


def test_hold_together_across_a_long_pause():
    class Trigger:
        def process_samples(self, block):
            return float(block[0] > 0.05)

        def reset(self):
            pass

    s = Segmenter(16000, 450)
    s.vad = Trigger()

    def signal(n, power=0.2):
        return np.full(n * 512, power, dtype="float32")

    assert not s.push(signal(20), held=False, hold_only=True)
    events = s.push(signal(16), held=True, hold_only=True)
    events += s.push(signal(43, 0.0), held=True, hold_only=True)
    events += s.push(signal(13), held=True, hold_only=True)
    assert not any(e[0] == "final" for e in events)
    events += s.push(signal(7, 0.0), held=False, hold_only=True)
    complete = [data for tag, _, data in events if tag == "final"]
    assert len(complete) == 1 and np.sum(complete[0] > 0.1) == 29 * 512
    events = s.push(signal(15), held=False, hold_only=False) + s.push(
        signal(24, 0.0), held=False, hold_only=False
    )
    assert [e[0] for e in events].count("final") == 1


def test_no_input_on_silent_hotkey():
    s = Segmenter()
    events = s.push(np.zeros(512 * 60, dtype="float32"), held=True)
    events += s.push(np.zeros(512 * 10, dtype="float32"), held=False)
    assert [e[0] for e in events] == ["start", "noise"]


def test_context_is_bounded():
    from kite.utterance import vocabulary

    words = vocabulary("youtube", "Codex, Firefox, codeX, me@example.org, " + "x" * 250)
    assert words.lower().count("codex") == 1
    assert "YouTube" in words and "Firefox" in words
    assert "@" not in words and len(words) <= 195


def test_retry_cannot_turn_negation_or_conversation_into_actions():
    from kite.utterance import needs_retry, suggestion

    assert needs_retry("I set open Google Chrome", True)
    assert not needs_retry("Come on, open Google Chrome.", True)
    assert not needs_retry('Type "open Google Chrome".', True)
    assert suggestion("I set open Google Chrome", "Open Google Chrome") == "Open Google Chrome"
    assert not suggestion("Do not open Google Chrome.", "Open Google Chrome")
    assert not suggestion("Let’s go there.", "Minimize Codex")
