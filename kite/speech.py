"""English voice loop. All audio lives in RAM, and capture starts only on request."""

import os
import queue
import re
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import soxr
from pysilero_vad import SileroVoiceActivityDetector

from .inference import ROOT, available

RATE = 16000
BLOCK = 512  # 32 ms speech detection windows
DLL_DIRS = []


def enable_cuda():
    folders = [ROOT / "cuda", Path(sys.prefix) / "Lib/site-packages/nvidia/cudnn/bin"]
    if not all(p.exists() for p in folders):
        return False
    for folder in folders:
        if str(folder) not in os.environ["PATH"].split(os.pathsep):
            os.environ["PATH"] = str(folder) + os.pathsep + os.environ["PATH"]
        DLL_DIRS.append(os.add_dll_directory(str(folder)))
    return True


@dataclass
class Transcript:
    text: str
    certain: bool
    seconds: float


class Ear:
    def __init__(self):
        self.model = None
        self.backend = ""
        self.lock = threading.Lock()

    def load(self):
        with self.lock:
            if self.model is not None:
                return self.backend
            os.environ["HF_HUB_OFFLINE"] = "1"
            gpu = available() > 2000 and enable_cuda()
            from faster_whisper import WhisperModel

            for device in ["cuda", "cpu"] if gpu else ["cpu"]:
                try:
                    self.model = WhisperModel(
                        str(ROOT / "whisper"),
                        device=device,
                        compute_type="int8_float16" if device == "cuda" else "int8",
                        cpu_threads=5,
                        local_files_only=True,
                        num_workers=1,
                    )
                    self.backend = device.upper()
                    self._decode(np.zeros(RATE, dtype=np.float32), True)
                    return self.backend
                except Exception:
                    self.model = None
                    if device == "cpu":
                        raise

    def _decode(self, wave, partial=False):
        # Bound speech gain and remove DC. Do not hard-trim consonants at either end.
        x = np.array(wave, dtype=np.float32, copy=True)
        x -= x.mean()
        peak = float(np.abs(x).max())
        x = np.clip(x * min(30.0, 0.85 / max(0.001, peak)), -1, 1)
        started = time.perf_counter()
        fragments, _ = self.model.transcribe(
            x,
            language="en",
            task="transcribe",
            condition_on_previous_text=False,
            temperature=0,
            beam_size=1 if partial else 3,
            without_timestamps=True,
            max_new_tokens=120,
            compression_ratio_threshold=2.3,
            vad_filter=False,
            no_speech_threshold=0.52,
            repetition_penalty=1.03,
            initial_prompt="Windows controls. Click, clear, type, scroll, select, point.",
        )
        parts = list(fragments)
        text = " ".join(s.text.strip() for s in parts).strip()
        certain = bool(parts) and all(s.avg_logprob > -0.93 and s.no_speech_prob < 0.55 for s in parts)
        if re.fullmatch(r"(?i)(?:thank you(?: for watching)?|subscribe|music|[. ]+)[.!?]*", text):
            text = ""
            certain = False
        return Transcript(text, certain, time.perf_counter() - started)

    def transcribe(self, wave, partial=False):
        if self.model is None:
            self.load()
        with self.lock:
            return self._decode(wave, partial)


class Segmenter:
    """A rolling pre-buffer and separate start/end thresholds avoid chopping up short commands."""

    def __init__(self, rate=RATE, pause_ms=640):
        self.vad = SileroVoiceActivityDetector()
        self.rate = int(rate)
        self.silence = round(pause_ms / 32)
        self.resampler = (
            soxr.ResampleStream(self.rate, RATE, 1, dtype="float32", quality="LQ")
            if self.rate != RATE
            else None
        )
        self.chunk_index = 0
        self.reset()

    def reset(self):
        self.vad.reset()
        if self.resampler:
            self.resampler.clear()
        self.buffer = np.empty(0, dtype=np.float32)
        self.waiting = deque(maxlen=13)
        self.voice = []
        self.positive = 0
        self.quiet = 0
        self.active = False
        self.voice_count = 0
        self.next_partial = 30
        self.sample_id = 0
        self.reject_until_quiet = False

    def push(self, samples):
        x = np.asarray(samples, dtype=np.float32).reshape(-1)
        if self.resampler:
            x = self.resampler.resample_chunk(x)
        self.buffer = np.concatenate((self.buffer, x))
        res = []
        while len(self.buffer) >= BLOCK:
            block, self.buffer = self.buffer[:BLOCK].copy(), self.buffer[BLOCK:]
            level = float(np.max(np.abs(block)))
            detect = np.clip(block * min(12, 0.42 / max(level, 0.012)), -1, 1)
            p = (
                self.vad.process_samples(detect.tolist())
                if level > 0.0001
                else self.vad.process_samples(block.tolist())
            )
            speech = p > 0.40 and level > 0.0005
            self.sample_id += 1
            if self.reject_until_quiet:
                self.quiet = 0 if speech else self.quiet + 1
                if self.quiet > self.silence:
                    self.reject_until_quiet = False
                    self.waiting.clear()
                    self.quiet = 0
                continue
            if not self.active:
                self.waiting.append(block)
                self.positive = (self.positive + 1) if speech else 0
                if self.positive < 2:
                    continue
                self.voice = list(self.waiting)
                self.waiting.clear()
                self.active = True
                self.quiet = 0
                self.voice_count = 2
                self.next_partial = len(self.voice) + 21
                self.chunk_index += 1
                res.append(("start", self.chunk_index, None))
                continue
            self.voice.append(block)
            self.voice_count += int(speech)
            self.quiet = 0 if p > 0.23 and level > 0.00035 else self.quiet + 1
            if self.quiet >= self.silence:
                if self.voice_count >= 3:
                    res.append(
                        (
                            "final",
                            self.chunk_index,
                            np.concatenate(self.voice[: len(self.voice) - self.quiet + 7]),
                        )
                    )
                else:
                    res.append(("noise", self.chunk_index, None))
                self.waiting.extend(self.voice[-8:])
                self.voice.clear()
                self.active = False
                self.positive = 0
                self.quiet = 0
            elif len(self.voice) > 900:
                self.active = False
                self.voice.clear()
                self.positive = 0
                self.reject_until_quiet = True
                res.append(("overlong", self.chunk_index, None))
            elif len(self.voice) >= self.next_partial and self.quiet < 5:
                self.next_partial += 25 if len(self.voice) < 180 else 48
                res.append(("partial", self.chunk_index, np.concatenate(self.voice)))
        return res


def inputs():
    import sounddevice as sd

    rows = []
    for index, dev in enumerate(sd.query_devices()):
        host = sd.query_hostapis(dev["hostapi"])["name"]
        if dev["max_input_channels"] and host == "Windows WASAPI":
            rows.append((index, dev["name"]))
    rows.sort(
        key=lambda item: (
            0
            if item[0]
            == sd.query_hostapis(sd.query_devices(kind="input")["hostapi"])["default_input_device"]
            else 1
        )
    )
    return rows


def microphone(device):
    import sounddevice as sd

    idx = None if device is None else int(device)
    if idx is None:
        try:
            rows = inputs()
            if rows:
                host = sd.query_hostapis(sd.query_devices(rows[0][0])["hostapi"])
                idx = host["default_input_device"] if host["default_input_device"] >= 0 else rows[0][0]
        except Exception:
            pass
    dev = sd.query_devices(idx, "input")
    rate = int(dev["default_samplerate"])
    for channels in dict.fromkeys([1, min(2, dev["max_input_channels"])]):
        try:
            sd.check_input_settings(device=idx, samplerate=rate, channels=channels, dtype="float32")
            return idx, rate, channels, dev["name"]
        except sd.PortAudioError:
            continue
    raise RuntimeError("No compatible microphone format.")


class Listening:
    """Continuous capture plus a single decoder. Final segments outrank partial hypotheses."""

    def __init__(self, ear, notify, echo_filter, device=None, pause_ms=640):
        self.ear = ear
        self.notify = notify
        self.echo_filter = echo_filter
        self.device = device
        self.pause_ms = pause_ms
        self.cancelled = threading.Event()
        self.queue = queue.PriorityQueue()
        self.latest_final = 0
        self.count = 0

    def start(self):
        self.reader = threading.Thread(target=self._read, daemon=True, name="Kite microphone")
        self.reader.start()

    def join(self):
        if hasattr(self, "reader"):
            self.reader.join(0.4)
        if hasattr(self, "decoder"):
            self.decoder.join(0.35)

    def stop(self):
        self.cancelled.set()
        self.queue.put((-1, 0, "end", 0, None))

    def process(self, events):
        for kind, serial, wave in events:
            if self.cancelled.is_set():
                return
            if kind in ("start", "noise", "overlong"):
                self.notify(kind, serial)
                continue
            if kind == "final":
                self.latest_final = serial
                self.notify("decoding", serial)
            elif self.ear.backend == "CPU" or self.queue.qsize():
                continue
            self.count += 1
            self.queue.put((0 if kind == "final" else 1, self.count, kind, serial, wave))

    def _decode(self):
        try:
            self.ear.load()
            if not self.cancelled.is_set():
                self.notify("primed", self.ear.backend)
        except Exception:
            self.notify("fault", "Could not load English speech. Run setup and check available memory.")
            self.stop()
            return
        while not self.cancelled.is_set():
            _, _, kind, serial, wave = self.queue.get()
            if kind == "end" or self.cancelled.is_set():
                return
            if kind == "partial" and serial <= self.latest_final:
                continue
            try:
                result = self.ear.transcribe(wave, kind == "partial")
                if self.cancelled.is_set():
                    return
                if kind == "partial" and serial <= self.latest_final:
                    continue
                self.notify(kind, (serial, result))
            except Exception:
                self.notify(
                    "fault", "Speech recognition stopped. Check the local English model and try again."
                )
                self.stop()

    def _read(self):
        import sounddevice as sd

        try:
            self.notify("loading", "Preparing English speech…")
            if self.cancelled.is_set():
                return
            device, sr, ch, name = microphone(self.device)
            segment = Segmenter(sr, self.pause_ms)
            self.decoder = threading.Thread(target=self._decode, daemon=True, name="Kite transcripts")
            self.decoder.start()
            last_meter = 0.0
            with sd.InputStream(
                device=device, samplerate=sr, channels=ch, dtype="float32", blocksize=0, latency="low"
            ) as stream:
                self.notify("open", (name, sr))
                while not self.cancelled.is_set():
                    raw, overflow = stream.read(max(128, sr // 50))
                    if self.cancelled.is_set():
                        return
                    x = raw[:, 0] if ch == 1 else raw[:, np.argmax(np.abs(raw).max(axis=0))]
                    if overflow:
                        segment.reset()
                        self.notify("drop", "Audio interrupted. Please say that again.")
                        continue
                    if self.echo_filter:
                        x = self.echo_filter(x, sr)
                    now = time.monotonic()
                    if now - last_meter > 0.055:
                        self.notify("level", min(1.0, float(np.sqrt(np.mean(x * x))) ** 0.5 * 2.35))
                        last_meter = now
                    self.process(segment.push(x))
        except Exception as e:
            if not self.cancelled.is_set():
                self.notify(
                    "fault",
                    "Could not listen. Check the input device and Windows microphone permissions. "
                    + type(e).__name__,
                )
        finally:
            self.stop()
