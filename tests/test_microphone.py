"""Simulate devices that open but fail to start, or start without callbacks."""

import threading
from types import SimpleNamespace

import pytest
import sounddevice as sd

from kite_live import windows_audio as wa


@pytest.fixture
def drivers(monkeypatch):
    shared = "Microphone Array"

    def device(name, api, hz):
        return dict(name=name, hostapi=api, max_input_channels=4, default_samplerate=hz)

    devices = [device(shared, 0, 48000), device(shared, 1, 44100), device("Unrelated input", 1, 48000)]
    apis = [
        dict(name="Windows WASAPI", default_input_device=0),
        dict(name="Windows DirectSound", default_input_device=1),
    ]
    monkeypatch.setattr(
        sd, "query_devices", lambda num=None, *args: devices if num is None else devices[num]
    )
    monkeypatch.setattr(sd, "query_hostapis", lambda n: apis[n])
    monkeypatch.setattr(sd, "WasapiSettings", lambda **kw: kw)
    return devices


class FakeStream:
    def __init__(self, job, events, **params):
        self.block = params["callback"]
        self.device = params["device"]
        self.ch = params["channels"]
        self.samplerate = params["samplerate"]
        self.events = events
        self.job = job
        self.active = False
        self.events.append(("open", self.device, self.ch))
        if job == "open failed":
            raise sd.PortAudioError("Device unavailable", -9985)

    def start(self):
        self.events.append(("start", self.device, self.ch))
        if self.job == "denied":
            raise PermissionError()
        if self.job == "host error":
            raise sd.PortAudioError(
                "Error starting stream", -9999, (3, 0, "WdmSyncIoctl: DeviceIoControl GLE = 0x00000490")
            )
        self.active = True
        if self.job == "no frames":
            return
        self.block("init", 480, None, SimpleNamespace(input_overflow=self.job == "overflow"))
        if self.job == "stopped":
            self.active = False

    def close(self, ignore_errors=True):
        self.active = False
        self.events.append(("close", self.device, self.ch))


def mock_streams(monkeypatch, *jobs):
    sequence = iter(jobs)
    streams = []
    events = []

    def factory(**params):
        stream = FakeStream(next(sequence), events, **params)
        streams.append(stream)
        return stream

    monkeypatch.setattr(sd, "InputStream", factory)
    return streams, events


@pytest.mark.parametrize("failure", ["host error", "no frames", "overflow", "stopped", "open failed"])
def test_retry_until_a_started_stream_delivers_frames(monkeypatch, drivers, failure):
    streams, events = mock_streams(monkeypatch, failure, "working")
    frames = []
    with wa.open_stream(
        None, lambda _, n, *args: frames.append(n), threading.Event(), timeout=0.005
    ) as data:
        assert data == ("Microphone Array", 48000, 1)
        assert streams[-1].active
        if len(streams) > 1:
            assert not streams[0].active and events.index(("close", 0, 4)) < events.index(
                ("open", 0, 1)
            )
            streams[0].block(None, 500, None, None)
        streams[-1].block(None, 480, None, None)
        assert frames == [480]
    streams[-1].block(None, 960, None, None)
    assert frames == [480]
    assert all(not s.active for s in streams)
    assert events.count(("close", 0, 1)) == 1


def test_compatibility_mode_stays_on_selected_input(monkeypatch, drivers):
    streams, _ = mock_streams(monkeypatch, *(["host error"] * 4), "working")
    with wa.open_stream("Microphone Array", lambda *_: None, threading.Event()) as data:
        assert data == ("Microphone Array", 44100, 4)
        assert [s.device for s in streams] == [0, 0, 0, 0, 1]


@pytest.mark.parametrize("ambiguous", [True, False])
def test_never_select_another_device_on_failure(monkeypatch, drivers, ambiguous):
    if ambiguous:
        drivers.append(drivers[1].copy())
    else:
        drivers[1]["name"] = "A second microphone"
    streams, _ = mock_streams(monkeypatch, *(["host error"] * 4))
    with pytest.raises(RuntimeError, match="-9999") as problem:
        with wa.open_stream("Microphone Array", lambda *_: None, threading.Event()):
            pytest.fail("Audio must not report ready")
    assert "WdmSyncIoctl" not in str(problem.value)
    assert all(s.device == 0 and not s.active for s in streams)


def test_do_not_open_a_different_microphone_after_unplug(monkeypatch, drivers):
    streams, _ = mock_streams(monkeypatch)
    with pytest.raises(RuntimeError, match="disconnected"):
        with wa.open_stream("USB microphone", lambda *_: None, threading.Event()):
            pytest.fail("Unexpected input substitution")
    assert streams == []


def test_no_retries_on_permission_denial(monkeypatch, drivers):
    streams, _ = mock_streams(monkeypatch, "denied")
    with pytest.raises(RuntimeError, match="denied"):
        with wa.open_stream(None, lambda *_: None, threading.Event()):
            pytest.fail("Unexpected input start")
    assert len(streams) == 1 and not streams[0].active


def test_stop_while_waiting_for_frames_closes_input(monkeypatch, drivers):
    streams, events = mock_streams(monkeypatch, "no frames")
    stop = threading.Event()
    timer = threading.Timer(0.04, stop.set)
    timer.start()
    try:
        with pytest.raises(InterruptedError):
            with wa.open_stream(None, lambda *_: None, stop):
                pytest.fail("An interrupted input cannot be used")
        assert events[-1] == ("close", 0, 4) and len(streams) == 1
    finally:
        timer.cancel()


def test_recognizer_failure_never_restarts_input(monkeypatch, drivers):
    streams, events = mock_streams(monkeypatch, "working")
    with pytest.raises(ValueError, match="recognizer"):
        with wa.open_stream(None, lambda *_: None, threading.Event()):
            raise ValueError("recognizer")
    assert events[-1] == ("close", 0, 4) and len(streams) == 1


@pytest.mark.parametrize("result,releases", [(0, 1), (1, 1), (-2147417850, 0)])
def test_apartment_lifetime(monkeypatch, result, releases):
    calls = []
    monkeypatch.setattr(wa, "_init", lambda ptr, flags: calls.append(flags) or result)
    monkeypatch.setattr(wa, "_uninit", lambda: calls.append("release"))
    with pytest.raises(RuntimeError, match="failure"):
        with wa.apartment():
            raise RuntimeError("failure")
    assert calls == [0] + ["release"] * releases
