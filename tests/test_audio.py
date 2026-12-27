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
