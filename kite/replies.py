"""Interruptible local speech output. Synthesis and playback never hold the action queue."""

import json
import queue
import re
import threading
import time
from difflib import SequenceMatcher

import numpy as np
import soxr

from .inference import ROOT


class NativeVoice:
    """Synthesize to memory so the Windows voice shares the same interrupt and echo handling."""

    def __init__(self):
        import pythoncom
        from win32com.client import Dispatch

        pythoncom.CoInitialize()
        self.dispatch = Dispatch
        self.voice = Dispatch("SAPI.SpVoice")

    def chunks(self, text):
        stream = self.dispatch("SAPI.SpMemoryStream")
        stream.Format.Type = 18  # 16 kHz PCM, 16-bit mono
        self.voice.AudioOutputStream = stream
        self.voice.Speak(text, 16)  # plain text, never interpret speech markup
        audio = np.frombuffer(stream.GetData(), dtype="<i2").astype("float32") / 32768
        if audio.size:
            yield audio * 0.88, 16000

    def warm(self):
        next(self.chunks("Ready."), None)


class LocalVoice:
    def __init__(self):
        import onnxruntime as rt
        from piper_tts import PiperVoice
        from piper_tts.config import PiperConfig, SynthesisConfig

        opts = rt.SessionOptions()
        opts.intra_op_num_threads = 4
        opts.inter_op_num_threads = 1
        opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
        model = ROOT / "en_US-lessac-medium.onnx"
        config = json.loads(model.with_suffix(".onnx.json").read_text(encoding="utf-8"))
        session = rt.InferenceSession(str(model), sess_options=opts, providers=["CPUExecutionProvider"])
        self.voice = PiperVoice(session=session, config=PiperConfig.from_dict(config))
        self.synth = SynthesisConfig(length_scale=0.96)
        self.cache = {}

    def chunks(self, text):
        if text in self.cache:
            yield self.cache[text]
            return
        for segment in self.voice.synthesize(text, self.synth):
            wave = segment.audio_float_array.astype("float32") * 0.55
            if len(wave):
                yield wave, segment.sample_rate

    def warm(self):
        for msg in ("Done.", "Listening.", "Please check the preview."):
            self.cache[msg] = next(self.chunks(msg))


def short_text(text):
    text = re.sub(r"https?://\S+", "link", text)
    text = re.sub(r"[\x00-\x1f#*_~\x60]+", " ", text)
    result = " ".join(text.split())
    if len(result) > 380:
        result = result[:365].rsplit(" ", 1)[0] + ". More on screen."
    return result


class Echo:
    """Match short microphone blocks against only Kite's own recent playback."""

    def __init__(self):
        self.history = np.zeros(4096, dtype=np.float32)
        self.spoken = ""
        self.updated = -100.0
        self.recent_mic = np.empty(0, dtype=np.float32)
        self.hold = 0

    def push(self, x, rate):
        data = soxr.resample(x, rate, 8000, quality="LQ")
        self.history = np.concatenate((self.history, data))[-4096:]
        self.updated = time.monotonic()

    def filter(self, x, rate):
        if time.monotonic() - self.updated > 0.4:
            self.recent_mic = np.empty(0, dtype=np.float32)
            self.hold = 0
            return x
        y = soxr.resample(np.ascontiguousarray(x), rate, 8000, quality="LQ")
        y -= np.mean(y)
        history = self.history
        if len(y) > len(history) or len(y) < 24:
            return x
        # A short voiced vowel may correlate with any unrelated reply. Require
        # a strong match or sustained agreement over roughly 100 ms.
        self.recent_mic = np.concatenate((self.recent_mic, y))[-800:]
        energy = y @ y
        if energy < 1e-6:
            return x
        sq = np.cumsum(np.concatenate(([0.0], history**2)))
        denom = np.sqrt(np.maximum(1e-10, (sq[len(y) :] - sq[: -len(y)]) * energy))
        correlation = np.max(np.abs(np.correlate(history, y)) / denom)
        sustained = 0.0
        past = self.recent_mic
        if correlation > 0.38 and len(past) >= 640:
            dist = sq[len(past) :] - sq[: -len(past)]
            norm = np.sqrt(np.maximum(1e-9, dist * (past @ past)))
            sustained = np.max(np.abs(np.correlate(history, past)) / norm)
        if correlation > 0.86 or sustained > 0.54:
            self.hold = 2
        if self.hold:
            self.hold -= 1
            return np.zeros_like(x)
        return x

    def repeated(self, text):
        if time.monotonic() - self.updated > 2.5:
            return False
        a = " ".join(re.findall(r"\w+", text.lower()))
        b = " ".join(re.findall(r"\w+", self.spoken.lower()))
        if not a or not b or a in ("stop", "stop listening", "cancel", "stop all", "wait"):
            return False
        return " " + a + " " in " " + b + " " or SequenceMatcher(None, a, b).ratio() > 0.77


class Speaker:
    def __init__(self, notice):
        self.notice = notice
        self.echo = Echo()
        self.generation = 0
        self.end_at = 0.0
        self.waiting = queue.Queue()
        self.outputting = threading.Event()
        self.closed = False
        self.model = None
        self.native = False
        threading.Thread(target=self.loop, daemon=True, name="Kite replies").start()

    def echo_gate(self):
        return self.outputting.is_set() or time.monotonic() < self.end_at

    def interrupt(self):
        self.generation += 1

    def say(self, msg):
        self.interrupt()
        text = short_text(msg)
        if text:
            self.waiting.put((self.generation, text))

    def warm(self):
        self.waiting.put((self.generation, None))

    def close(self):
        self.closed = True
        self.interrupt()
        self.waiting.put(None)

    def loop(self):
        while not self.closed:
            item = self.waiting.get()
            if item is None:
                return
            gen, text = item
            if gen != self.generation:
                continue
            try:
                if self.model is None:
                    self.model = NativeVoice() if self.native else LocalVoice()
                if text is None:
                    self.model.warm()
                    continue
                for wave, rate in self.model.chunks(text):
                    if gen != self.generation:
                        break
                    self.echo.spoken = text
                    self.play(gen, wave, rate)
            except Exception:
                self.notice("voice_error", "Spoken replies are unavailable. Check your audio output.")
            finally:
                if self.outputting.is_set():
                    self.end_at = time.monotonic() + 0.145
                    self.outputting.clear()
                    self.notice("speaking", False)

    def play(self, gen, wave, rate):
        import sounddevice as sd

        out = sd.query_devices(kind="output")
        sr = int(out["default_samplerate"])
        if rate != sr:
            wave = soxr.resample(wave, rate, sr, quality="LQ")
        channels = min(2, int(out["max_output_channels"]))
        samples = np.repeat(wave.reshape(-1, 1), channels, axis=1)
        if gen != self.generation:
            return
        self.outputting.set()
        self.notice("speaking", True)
        with sd.OutputStream(samplerate=sr, channels=channels, dtype="float32", latency="low") as stream:
            block = sr // 50
            for i in range(0, len(samples), block):
                if gen != self.generation:
                    stream.abort()
                    break
                self.echo.push(wave[i : i + block], sr)
                stream.write(samples[i : i + block])
