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
from .utterance import BASE_PROMPT, needs_retry, suggestion, vocabulary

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
    alternative: str = ""


class Ear:
    def __init__(self):
        self.model = None
        self.backend = ""
        self.model_name = ""
        self.terms = ""
        self.lock = threading.Lock()

    def load(self):
        with self.lock:
            if self.model is not None:
                return self.backend
            os.environ["HF_HUB_OFFLINE"] = "1"
            gpu = available() > 2000 and enable_cuda()
            from faster_whisper import WhisperModel

            paths = [(ROOT / "whisper-turbo", "Large v3 Turbo"), (ROOT / "whisper", "Medium English")]
            devices = ["cuda", "cpu"] if gpu else ["cpu"]
            for path, name, device in [
                (p, n, d) for d in devices for p, n in paths if (p / "model.bin").is_file()
            ]:
                try:
                    self.model = WhisperModel(
                        str(path),
                        device=device,
                        compute_type="int8_float16" if device == "cuda" else "int8",
                        cpu_threads=5,
                        local_files_only=True,
                        num_workers=1,
                    )
                    self.backend = device.upper()
                    self.model_name = name
                    self._decode(np.zeros(RATE, dtype=np.float32), True)
                    return self.backend
                except Exception:
                    self.model = None
            raise RuntimeError("No local Whisper model could be initialized. Run Setup.cmd.")

    def _decode(self, wave, partial=False, second=False):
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
            beam_size=1 if partial else 5 if second else 3,
            without_timestamps=True,
            max_new_tokens=120,
            compression_ratio_threshold=2.3,
            vad_filter=False,
            no_speech_threshold=0.52,
            repetition_penalty=1.03,
            initial_prompt="English desktop commands." if second else BASE_PROMPT,
            hotwords=(self.terms or vocabulary()) if second else self.terms or None,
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
            result = self._decode(wave, partial)
            if not partial and len(wave) < RATE * 9 and needs_retry(result.text, result.certain):
                # Retry this utterance while still in RAM. No new utterance, file or network call.
                try:
                    retry = self._decode(np.pad(wave, (3200, 4800)), second=True)
                except Exception:
                    return result
                result.seconds += retry.seconds
                if retry.certain:
                    result.alternative = suggestion(result.text, retry.text)
            return result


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
        # Keep the start of a quiet command, especially the first syllable
        # of "minimize", when the detector takes time to rise above room noise.
        self.waiting = deque(maxlen=19)
        self.voice = []
        self.positive = 0
        self.quiet = 0
        self.active = False
        self.voice_count = 0
        self.next_partial = 30
        self.sample_id = 0
        self.reject_until_quiet = False

        self.manual = False
        self.release_blocks = 0
        self.lockout = False

    def push(self, samples, held=False, hold_only=False):
        x = np.asarray(samples, dtype=np.float32).reshape(-1)
        if self.resampler:
            x = self.resampler.resample_chunk(x)
        self.buffer = np.concatenate((self.buffer, x))
        res = []
        while len(self.buffer) >= BLOCK:
            block, self.buffer = self.buffer[:BLOCK].copy(), self.buffer[BLOCK:]
            if self.lockout:
                if not held:
                    self.lockout = False
                continue
            if held and not self.manual:
                # An explicit turn takes priority over unfinished ambient speech.
                self.manual = True
                self.reject_until_quiet = False
                self.voice = [] if hold_only else list(self.waiting)[-5:]
                self.waiting.clear()
                self.active = True
                self.positive = self.quiet = self.voice_count = 0
                self.chunk_index += 1
                self.next_partial = 22
                res.append(("start", self.chunk_index, None))
            level = float(np.max(np.abs(block)))
            if hold_only and not self.manual:
                continue
            detect = np.clip(block * min(12, 0.42 / max(level, 0.012)), -1, 1)
            p = (
                self.vad.process_samples(detect.tolist())
                if level > 0.0001
                else self.vad.process_samples(block.tolist())
            )
            speech = p > 0.40 and level > 0.0005
            if self.manual:
                self.voice.append(block)
                self.voice_count += int(speech)
                self.release_blocks = 0 if held else self.release_blocks + 1
                if len(self.voice) >= 900:
                    self.lockout = held
                    res.append(("overlong", self.chunk_index, None))
                elif self.release_blocks >= 5:
                    if self.voice_count >= 2:
                        res.append(("final", self.chunk_index, np.concatenate(self.voice)))
                    else:
                        res.append(("noise", self.chunk_index, None))
                else:
                    if len(self.voice) >= self.next_partial and self.voice_count >= 3:
                        self.next_partial += 25
                        res.append(("partial", self.chunk_index, np.concatenate(self.voice)))
                    continue
                self.voice.clear()
                self.manual = self.active = False
                self.positive = self.quiet = self.release_blocks = 0
                self.vad.reset()
                continue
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
    defaults = {
        api["default_input_device"] for api in sd.query_hostapis() if api["name"] == "Windows WASAPI"
    }
    rows.sort(key=lambda item: item[0] not in defaults)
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
    # Many laptop microphone arrays accept only their full native layout in
    # shared WASAPI mode. Probe the actual count before standard layouts.
    native = int(dev["max_input_channels"])
    for channels in dict.fromkeys([native, 1, min(2, native)]):
        if channels < 1:
            continue
        try:
            sd.check_input_settings(device=idx, samplerate=rate, channels=channels, dtype="float32")
            return idx, rate, channels, dev["name"]
        except sd.PortAudioError:
            continue
    raise RuntimeError(f"No compatible input format for {dev['name']} at {rate} Hz, {native} channels.")


class MicArray:
    """Pick a live input channel, keeping the same channel throughout an utterance."""

    def __init__(self):
        self.energy = None
        self.channel = None

    def mono(self, block, speaking):
        if block.shape[1] == 1:
            return block[:, 0]
        energy = np.mean(np.square(block), axis=0)
        self.energy = energy if self.energy is None else self.energy * 0.75 + energy * 0.25
        best = int(np.argmax(self.energy))
        if (
            self.channel is None
            or (not speaking and self.energy[best] > 1.8 * self.energy[self.channel])
            or (energy[self.channel] < 1e-11 and energy[best] > 1e-7)
        ):
            self.channel = best
        return np.ascontiguousarray(block[:, self.channel])


def open_input(device):
    import sounddevice as sd

    try:
        index, rate, channels, name = microphone(device)
        stream = sd.InputStream(
            device=index, samplerate=rate, channels=channels, dtype="float32", blocksize=0, latency=0.10
        )
        return stream, rate, channels, name
    except (RuntimeError, sd.PortAudioError) as original:
        # Do not change microphones. Retry the same endpoint with Windows mixing.
        if device is None:
            devices = inputs()
            if not devices:
                raise original
            device = devices[0][0]
        info = sd.query_devices(device, "input")
        if sd.query_hostapis(info["hostapi"])["name"] != "Windows WASAPI":
            raise original
        rate = int(info["default_samplerate"])
        stream = sd.InputStream(
            device=device,
            samplerate=rate,
            channels=1,
            dtype="float32",
            blocksize=0,
            extra_settings=sd.WasapiSettings(auto_convert=True),
        )
        return stream, rate, 1, info["name"]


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
        self.hold_only = False
        self.shortcuts = False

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
        import ctypes

        import sounddevice as sd

        from . import windows as win

        reserved = False

        try:
            self.notify("loading", "Preparing English speech…")
            if self.cancelled.is_set():
                return
            if self.shortcuts:
                reserved = bool(win.U.RegisterHotKey(None, 61, 0x4000, win.wc.VK_F9))
                if self.hold_only and not reserved:
                    self.notify("fault", "F9 is in use by another app. Choose hands-free in settings.")
                    return
            message = win.w.MSG()
            source, sr, ch, name = open_input(self.device)
            last_meter = 0.0
            array = MicArray()
            segment = Segmenter(sr, self.pause_ms)
            with source as stream:
                self.notify("open", (name, sr, ch))
                if self.shortcuts:
                    self.notify("shortcut", reserved)
                self.decoder = threading.Thread(target=self._decode, daemon=True, name="Kite transcripts")
                self.decoder.start()
                while not self.cancelled.is_set():
                    raw, overflow = stream.read(max(128, sr // 50))
                    if self.cancelled.is_set():
                        return
                    held = False
                    if reserved:
                        while win.U.PeekMessageW(ctypes.byref(message), None, 0x312, 0x312, 1):
                            pass
                        held = win.down(win.wc.VK_F9)
                    x = array.mono(raw, segment.active)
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
                    self.process(segment.push(x, held, self.hold_only))
        except Exception as e:
            if not self.cancelled.is_set():
                detail = (
                    str(e)[:155] if isinstance(e, (sd.PortAudioError, RuntimeError)) else type(e).__name__
                )
                self.notify(
                    "fault", "Microphone unavailable. " + detail + " Try another input in settings."
                )
        finally:
            if reserved:
                win.U.UnregisterHotKey(None, 61)
            self.stop()
