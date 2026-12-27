"""Thread-scoped Windows audio initialization and verified microphone startup."""

import ctypes
import threading
import time
from contextlib import contextmanager

# PortAudio's Windows initialization can run on the thread which imported
# sounddevice. Windows audio clients also need COM on their own calling thread.
_ole = ctypes.WinDLL("ole32")
_init = _ole.CoInitializeEx
_init.restype = ctypes.c_long
_init.argtypes = (ctypes.c_void_p, ctypes.c_ulong)
_uninit = _ole.CoUninitialize
_uninit.restype = None
_uninit.argtypes = ()
_CHANGED_MODE = 0x80010106


@contextmanager
def apartment(*, sta=False):
    result = _init(None, 2 if sta else 0) & 0xFFFFFFFF
    if result not in (0, 1, _CHANGED_MODE):
        raise RuntimeError("Windows could not initialize audio on this thread.")
    try:
        yield
    finally:
        # S_OK and S_FALSE both acquired a reference. If the host has already
        # selected a different apartment then its reference belongs to the host.
        if result in (0, 1):
            _uninit()


def inputs():
    import sounddevice as sd

    devices = []
    for i, info in enumerate(sd.query_devices()):
        api = sd.query_hostapis(info["hostapi"])
        if info["max_input_channels"] and api["name"] == "Windows WASAPI":
            devices.append((i, info["name"], i == api["default_input_device"]))
    return sorted(devices, key=lambda d: not d[2])


def device_info(device):
    import sounddevice as sd

    candidates = inputs()
    if device:
        found = [item for item in candidates if item[1] == device]
        if not found:
            raise RuntimeError(
                "That microphone is disconnected. Select another input in Settings → Voice."
            )
        if len(found) > 1:
            raise RuntimeError("Two inputs have that name. Choose Windows default in Settings → Voice.")
        index = found[0][0]
    else:
        index = candidates[0][0] if candidates else sd.default.device[0]
    if index is None or index < 0:
        raise RuntimeError("No microphone found. Connect one and try Listen again.")
    dev = sd.query_devices(index, "input")
    return index, int(dev["default_samplerate"]), int(dev["max_input_channels"]), dev["name"]


def formats(sd, index, rate, count, name):
    """Keep the selected endpoint. Never try a different mic or a loopback device."""
    host = sd.query_hostapis(sd.query_devices(index)["hostapi"])["name"]
    for n in dict.fromkeys((count, 1, min(count, 2))):
        if 0 < n <= count:
            yield index, rate, n, None
    if host != "Windows WASAPI":
        return
    yield index, rate, 1, sd.WasapiSettings(auto_convert=True)
    # Another shared-mode host for the same endpoint can work when WASAPI
    # rejects all formats. Do not match partial or ambiguous device names.
    mirrors = []
    names = 0
    for i, dev in enumerate(sd.query_devices()):
        if dev["max_input_channels"] <= 0 or dev["name"] != name:
            continue
        driver = sd.query_hostapis(dev["hostapi"])["name"]
        if driver == "Windows WASAPI":
            names += 1
        if driver == "Windows DirectSound" and dev["max_input_channels"] == count:
            mirrors.append((i, int(dev["default_samplerate"]), count, None))
    if names == 1 and len(mirrors) == 1:
        yield mirrors[0]


class _Probe:
    """Do not enqueue samples from an attempt that failed to start."""

    def __init__(self, deliver):
        self.live = threading.Event()
        self.deliver = deliver
        self.accept = False

    def __call__(self, block, frames, timing, status):
        if self.accept:
            self.deliver(block, frames, timing, status)
        elif frames > 0 and not getattr(status, "input_overflow", False):
            self.live.set()


def _start(sd, device, callback, stopped, timeout):
    index, rate, count, name = device_info(device)
    last = None
    for idx, hz, channels, extra in formats(sd, index, rate, count, name):
        if stopped.is_set():
            raise InterruptedError()
        stream = None
        probe = _Probe(callback)
        try:
            stream = sd.InputStream(
                device=idx,
                samplerate=hz,
                channels=channels,
                dtype="float32",
                blocksize=0,
                latency=0.1,
                extra_settings=extra,
                callback=probe,
            )
            stream.start()
            deadline = time.monotonic() + timeout
            while not probe.live.wait(0.025):
                if stopped.is_set():
                    raise InterruptedError()
                if time.monotonic() >= deadline or not stream.active:
                    raise TimeoutError("No input callbacks.")
            if stopped.is_set():
                raise InterruptedError()
            if not stream.active:
                raise TimeoutError("The microphone stopped during startup.")
            probe.accept = True
            return stream, probe, name, hz, channels
        except (sd.PortAudioError, OSError, ValueError) as e:
            last = e
            if stream is not None:
                stream.close(ignore_errors=True)
            if stopped.is_set():
                raise InterruptedError() from e
            if isinstance(e, PermissionError):
                raise RuntimeError(
                    "Windows denied microphone access. Enable desktop apps under Privacy & security → Microphone."
                ) from e
    code = next((arg for arg in getattr(last, "args", ()) if type(arg) is int and arg < 0), None)
    detail = f" (audio error {code})" if code else ""
    raise RuntimeError(
        "Windows couldn’t start this microphone"
        + detail
        + ". Check Settings → Voice, close any app using it exclusively and try Listen again."
    ) from last


@contextmanager
def open_stream(device, callback, stopped, *, timeout=1.15):
    """Own all input resources until the capture loop exits, even on failure."""
    with apartment():
        import sounddevice as sd

        stream, probe, name, hz, channels = _start(sd, device, callback, stopped, timeout)
        try:
            yield name, hz, channels
        finally:
            probe.accept = False
            stream.close(ignore_errors=True)
