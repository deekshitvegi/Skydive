"""Local speech worker. The audio callback never loads a model or blocks on decoding."""

from __future__ import annotations

import collections
import multiprocessing
import os
import queue
import re
import sys
import threading
import time
from pathlib import Path

from . import language
from .paths import DATA, gpu_memory, private_env

RATE = 16000
F9 = 0x78
SAMPLES = 512
LABELS = {
    "codex": "Codex, message box, text box, click, type, draft, minimize",
    "chrome": "Google Chrome, tab, current tab, address bar, new tab, close tab, search",
    "youtube": "YouTube, full screen, exit full screen, video, Chrome",
    "calculator": "Calculator, plus, minus, times, divided by, equals, clear",
    "notepad": "Notepad, type, text box, editor",
}
BASE = "English desktop commands. Google Chrome, YouTube, Codex, Calculator. Open, minimize, type, click, scroll."
SECOND_PASS = "Desktop commands. Exit full screen. Move the mouse. Open a new tab. Click the text box. Minimize the window."


def terms(context, custom):
    result = []
    seen = set()
    for word in (
        "Cancel, stop, pause, "
        + LABELS.get(context, "")
        + ","
        + custom
        + ",Kite,Google Chrome,YouTube,Codex"
    ).split(","):
        word = " ".join(word.split())
        if (
            len(word) < 2
            or len(word) > 36
            or len(word.split()) > 4
            or not re.fullmatch(r"[\w '\-.+#]+", word)
        ):
            continue
        if word.casefold() in seen:
            continue
        seen.add(word.casefold())
        if len(", ".join(result + [word])) < 190:
            result.append(word)
    return ", ".join(result)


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
        chosen = next((item for item in candidates if item[1] == device), None)
        if not chosen:
            raise RuntimeError("That microphone is disconnected. Select a different one in settings.")
        index = chosen[0]
    else:
        index = candidates[0][0] if candidates else sd.default.device[0]
    dev = sd.query_devices(index, "input")
    return (
        index,
        int(dev["default_samplerate"]),
        int(dev["max_input_channels"]),
        dev["name"],
    )


def open_stream(device, callback):
    import sounddevice as sd

    index, rate, count, name = device_info(device)
    for channels in dict.fromkeys([count, 1, min(count, 2)]):
        if channels < 1:
            continue
        try:
            sd.check_input_settings(device=index, samplerate=rate, channels=channels, dtype="float32")
            stream = sd.InputStream(
                device=index,
                samplerate=rate,
                channels=channels,
                dtype="float32",
                blocksize=0,
                latency=0.1,
                callback=callback,
            )
            return stream, name, rate, channels
        except sd.PortAudioError:
            continue
    if sd.query_hostapis(sd.query_devices(index)["hostapi"])["name"] == "Windows WASAPI":
        stream = sd.InputStream(
            device=index,
            samplerate=rate,
            channels=1,
            dtype="float32",
            extra_settings=sd.WasapiSettings(auto_convert=True),
            latency=0.10,
            callback=callback,
        )
        return stream, name, rate, 1
    raise RuntimeError("Windows could not start this microphone.")


class VoiceTurns:
    def __init__(self, rate, pause_ms, manual_only=False):
        import numpy as np
        import soxr
        from pysilero_vad import SileroVoiceActivityDetector

        self.vad = SileroVoiceActivityDetector()
        self.pause = max(8, round(pause_ms / 32))
        self.manual_only = manual_only
        self.convert = (
            soxr.ResampleStream(rate, RATE, 1, dtype="float32", quality="LQ") if rate != RATE else None
        )
        self.serial = 0
        self.energy = None
        self.channel = 0
        self.pending = np.zeros(0, dtype="float32")
        self.pre = collections.deque(maxlen=18)
        self.wait_release = False
        self.reset()

    def reset(self):
        self.parts = []
        self.manual = False
        self.silent = 0
        self.voiced = 0
        self.start_count = 0
        self.tail = 0
        self.partial = 38
        self.vad.reset()
        self.pre.clear()

    def drop(self):
        self.reset()
        self.pending = self.pending[:0]
        if self.convert:
            self.convert.clear()
        self.wait_release = True

    def mono(self, block):
        import numpy as np

        if block.ndim == 1:
            return block
        if block.shape[1] == 1:
            return block[:, 0]
        power = np.mean(block * block, axis=0)
        self.energy = power if self.energy is None else 0.74 * self.energy + 0.26 * power
        best = int(np.argmax(self.energy))
        if (not self.parts and self.energy[best] > 1.6 * self.energy[self.channel]) or (
            power[self.channel] < 1.0e-11 and power[best] > 1.0e-6
        ):
            self.channel = best
        return np.ascontiguousarray(block[:, self.channel])

    def push(self, audio, held):
        import numpy as np

        samples = self.convert.resample_chunk(audio) if self.convert else audio
        self.pending = np.concatenate((self.pending, samples))
        events = []
        while len(self.pending) >= SAMPLES:
            x = self.pending[:SAMPLES].copy()
            self.pending = self.pending[SAMPLES:]
            if self.wait_release:
                if not held:
                    self.wait_release = False
                continue
            if self.manual_only and not self.manual and not held:
                continue
            peak = float(np.max(np.abs(x)))
            confidence = self.vad.process_samples(
                np.clip(x * min(10, 0.42 / max(peak, 0.014)), -1.0, 1.0).tolist()
            )
            voiced = confidence >= 0.38 and peak > 0.00042
            if held and not self.manual:
                self.reset()
                self.manual = True
                self.serial += 1
                events.append(("speech", self.serial, None))
            if self.parts or self.manual:
                self.parts.append(x)
                self.voiced += int(voiced)
                self.silent = 0 if confidence > 0.2 and peak > 0.00029 else self.silent + 1
                self.tail = self.tail + 1 if not held else 0
                if len(self.parts) >= 890:
                    events.append(("too_long", self.serial, None))
                    self.reset()
                    self.wait_release = True
                    continue
                finished = self.tail >= 5 if self.manual else self.silent >= self.pause
                if finished:
                    if self.voiced >= (2 if self.manual else 3):
                        stop = (
                            len(self.parts)
                            if self.manual
                            else len(self.parts) - max(0, self.silent - 7)
                        )
                        events.append(("final", self.serial, np.concatenate(self.parts[:stop])))
                    else:
                        events.append(("quiet", self.serial, None))
                    self.reset()
                elif len(self.parts) >= self.partial and self.voiced >= 3 and self.silent < 6:
                    events.append(("partial", self.serial, np.concatenate(self.parts)))
                    self.partial += 27 if self.partial < 150 else 55
                continue
            self.pre.append(x)
            self.start_count = self.start_count + 1 if voiced else 0
            if self.start_count >= 2:
                self.serial += 1
                self.parts = list(self.pre)
                self.pre.clear()
                self.voiced = self.start_count
                self.silent = 0
                self.partial = len(self.parts) + 21
                events.append(("speech", self.serial, None))
        return events


class Decoder:
    def __init__(self):
        self.handles = []
        self.model = None
        self.mode = ""

    def load(self):
        import numpy as np

        private_env()
        cuda = gpu_memory() > 1950
        if cuda:
            for folder in (
                DATA / "cuda",
                Path(sys.prefix) / "Lib/site-packages/nvidia/cudnn/bin",
            ):
                if folder.is_dir():
                    self.handles.append(os.add_dll_directory(str(folder)))
                    os.environ["PATH"] = str(folder) + os.pathsep + os.environ["PATH"]
                else:
                    cuda = False
        from faster_whisper import WhisperModel

        for gpu in [True, False] if cuda else [False]:
            try:
                self.model = WhisperModel(
                    str(DATA / "whisper-turbo"),
                    device="cuda" if gpu else "cpu",
                    compute_type="int8_float16" if gpu else "int8",
                    local_files_only=True,
                    cpu_threads=5,
                    num_workers=1,
                )
                self.mode = "GPU" if gpu else "CPU"
                # Exercise the actual inference path before reporting ready. The normal
                # silence gate returns early on zeros, so it cannot warm CUDA kernels.
                warm = np.zeros(RATE, dtype="float32")
                warm[160:340] = 0.001
                self.decode(warm, True, "", "")
                return
            except Exception:
                self.model = None
        raise RuntimeError("Check the local speech model and restart voice.")

    def decode(self, wave, partial, context, custom, draft=False):
        import numpy as np

        x = np.array(wave, copy=True, dtype="float32")
        x -= x.mean()
        peak = float(np.max(np.abs(x)))
        if peak < 0.00025:
            return "", False, ""
        x = np.clip(x * min(36, 0.85 / max(0.001, peak)), -1.0, 1.0)

        def run(alt, short=False):
            audio = x
            hints = custom if draft or alt else terms(context, custom)
            prompt = "English dictation." if draft else SECOND_PASS if alt else BASE
            if short:
                prompt = "Windows voice commands. Cancel. Stop. Pause. Repeat. Open the app. Click. Type. Scroll."
                hints = terms(context, custom)
            fragments, _ = self.model.transcribe(
                audio,
                language="en",
                task="transcribe",
                temperature=0,
                beam_size=1 if partial else 4 if alt else 3,
                condition_on_previous_text=False,
                without_timestamps=True,
                vad_filter=False,
                max_new_tokens=166,
                initial_prompt=prompt,
                hotwords=hints or None,
                repetition_penalty=1.0 if alt else 1.04,
            )
            pieces = list(fragments)
            text = " ".join(f.text.strip() for f in pieces).strip()
            confident = bool(pieces) and all(
                f.avg_logprob > -0.97 and f.no_speech_prob < 0.57 for f in pieces
            )
            return text, confident

        text, ok = run(False)
        if (
            not partial
            and not draft
            and language.norm(text)
            in (
                "thank you for watching",
                "subscribe",
                "music",
                "you",
                "subtitles by",
                "thank you",
            )
        ):
            return "", False, ""
        if partial or len(wave) > RATE * 10:
            return text, ok, ""
        raw = language.norm(text)
        cmd = language.direct(text)
        # For a very short ambiguous sound, only a stop or cancel may replace
        # the first reading. Never use a retry to approve a pending action.
        if (
            raw
            and len(raw.split()) <= 2
            and cmd.verb in ("unknown", "key")
            and not language.DENY.search(raw)
        ):
            retry, good = run(True, short=True)
            if good and language.direct(retry).verb in ("cancel", "stop", "mute"):
                return retry, True, ""
            if draft or cmd.verb == "key":
                return text, ok, ""
            if good and language.direct(retry).verb in ("open", "minimize", "restore", "maximize"):
                return text, False, retry
            return text, ok, ""
        if draft:
            return text, ok, ""
        if (
            raw
            and not language.DENY.search(raw)
            and (not ok or cmd.uncertain or (cmd.verb == "unknown" and len(raw.split()) < 10))
        ):
            try:
                retry, good = run(True)
                if good and retry and not language.DENY.search(language.norm(retry)):
                    candidate = language.direct(retry)
                    if candidate == cmd and ok:
                        return text, True, ""
                    if cmd.verb == candidate.verb == "close_tab":
                        # A second interpretation of "bar" can help explain it.
                        # It may never relax the confirmation for a close.
                        return text, ok, retry
                    if good and candidate.verb not in ("clarify", "unknown") and retry != text:
                        return text, False, retry
            except Exception:
                pass
        return text, ok, ""


class Playback:
    """A background voice with a short, in-memory echo reference."""

    def __init__(self, emit, voice):
        import numpy as np

        self.output = queue.Queue()
        self.emit = emit
        self.epoch = 0
        self.ref = np.zeros(4800, dtype="float32")
        self.played = -100.0
        self.phrase = ""
        self.voice = voice
        self.closed = False
        self.piper = None
        self.sapi = None
        self.thread = threading.Thread(target=self._run, daemon=True, name="Voice output")
        self.thread.start()

    def interrupt(self):
        self.epoch += 1

    def say(self, text):
        self.interrupt()
        if self.voice == "Off":
            return
        msg = " ".join(re.sub(r"https?://\S+|[*#_\x60]", " ", text).split())[:350]
        if msg:
            self.output.put((self.epoch, msg))

    def reject(self, chunk, sr):
        if time.monotonic() - self.played > 0.38:
            return chunk
        import numpy as np
        import soxr

        x = soxr.resample(chunk, sr, 8000, quality="LQ")
        if len(x) < 70 or len(x) > len(self.ref):
            return chunk
        y = self.ref
        power = x @ x
        if power < 1e-6:
            return chunk
        total = np.cumsum(np.r_[0.0, y.astype("float64") ** 2])
        energy = np.maximum(1e-10, total[len(x) :] - total[: -len(x)])
        peak = np.max(abs(np.correlate(y, x)) / np.sqrt(energy * power))
        return np.zeros_like(chunk) if peak > 0.78 else chunk

    def echo(self, text):
        if not text or time.monotonic() - self.played > 1.8:
            return False
        phrase = language.norm(text)
        return (
            len(phrase) >= 3
            and phrase not in ("stop", "cancel", "pause mic", "stop listening")
            and (" " + phrase + " ") in (" " + language.norm(self.phrase) + " ")
        )

    def render(self, text):
        import numpy as np

        if self.voice == "Windows":
            import pythoncom
            from win32com.client import Dispatch

            if self.sapi is None:
                pythoncom.CoInitialize()
                self.sapi = Dispatch("SAPI.SpVoice")
            stream = Dispatch("SAPI.SpMemoryStream")
            stream.Format.Type = 18
            self.sapi.AudioOutputStream = stream
            self.sapi.Speak(text, 16)
            yield (
                np.frombuffer(stream.GetData(), dtype="<i2").astype("float32") / 32768,
                16000,
            )
            return
        if self.piper is None:
            import json

            import onnxruntime as rt
            from piper_tts import PiperVoice
            from piper_tts.config import PiperConfig

            path = DATA / "en_US-lessac-medium.onnx"
            opts = rt.SessionOptions()
            opts.intra_op_num_threads = 3
            opts.inter_op_num_threads = 1
            opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
            session = rt.InferenceSession(
                str(path), sess_options=opts, providers=["CPUExecutionProvider"]
            )
            settings = json.loads(path.with_suffix(".onnx.json").read_text(encoding="utf8"))
            self.piper = PiperVoice(session=session, config=PiperConfig.from_dict(settings))
        for chunk in self.piper.synthesize(text):
            yield chunk.audio_float_array.astype("float32"), chunk.sample_rate

    def _run(self):
        import numpy as np
        import sounddevice as sd
        import soxr

        while True:
            job = self.output.get()
            if job is None:
                return
            epoch, text = job
            if epoch != self.epoch:
                continue
            try:
                info = sd.query_devices(kind="output")
                rate = int(info["default_samplerate"])
                ch = min(2, info["max_output_channels"])
                for audio, sr in self.render(text):
                    if self.epoch != epoch:
                        break
                    mono = soxr.resample(audio * 0.6, sr, rate, quality="LQ")
                    wave = np.repeat(mono[:, None], ch, axis=1)
                    step = rate // 50
                    self.phrase = text
                    self.emit("play", True)
                    with sd.OutputStream(
                        samplerate=rate, channels=ch, dtype="float32", latency="low"
                    ) as out:
                        for i in range(0, len(wave), step):
                            if self.epoch != epoch:
                                out.abort()
                                break
                            self.ref = np.concatenate(
                                (
                                    self.ref,
                                    soxr.resample(mono[i : i + step], rate, 8000, quality="LQ"),
                                )
                            )[-4800:]
                            self.played = time.monotonic()
                            out.write(wave[i : i + step])
            except Exception:
                self.emit("speaker_error", "Check your audio output or switch voices.")
            finally:
                self.emit("play", False)


class Listener:
    def __init__(self, settings, emit, player):
        self.player = player
        self.settings = settings
        self.emit = emit
        self.quit = threading.Event()
        self.chunks = queue.Queue(170)
        self.lost = threading.Event()
        self.context = ""
        self.draft = False
        self.decode_queue = queue.PriorityQueue()
        self.newest = 0
        self.order = 0
        self.ear = Decoder()
        self.manual = False
        self.forced = False

    def audio_callback(self, block, frames, timing, status):
        if self.quit.is_set():
            return
        if getattr(status, "input_overflow", False):
            self.lost.set()
        try:
            self.chunks.put_nowait((time.monotonic(), block.copy(), self.forced))
        except queue.Full:
            self.lost.set()

    def submit(self, events):
        for tag, serial, wave in events:
            if tag == "speech":
                self.player.interrupt()
            if wave is None:
                self.emit(tag, serial)
                continue
            if tag == "partial" and (self.ear.mode != "GPU" or self.decode_queue.qsize()):
                continue
            if tag == "final":
                self.newest = serial
                self.emit("decoding", serial)
            self.order += 1
            self.decode_queue.put(
                (
                    int(tag == "partial"),
                    self.order,
                    (tag, serial, wave, self.context, self.draft, time.monotonic()),
                )
            )

    def decode(self):
        try:
            self.ear.load()
            self.emit("ready", self.ear.mode)
            while not self.quit.is_set():
                try:
                    _, _, item = self.decode_queue.get(timeout=0.3)
                except queue.Empty:
                    continue
                tag, serial, wave, context, draft, ended = item
                partial = tag == "partial"
                if partial and self.newest >= serial:
                    continue
                text, ok, alt = self.ear.decode(wave, partial, context, self.settings["words"], draft)
                del wave, item
                if self.quit.is_set():
                    return
                if partial and self.newest >= serial:
                    continue
                if self.settings["echo"] and self.player.echo(text):
                    if not partial:
                        self.emit("quiet", serial)
                    continue
                latency = time.monotonic() - ended
                if not partial and latency > 20:
                    self.emit("drop", "That turn expired. I did not run it.")
                    continue
                self.emit(tag, (serial, text, ok, alt, latency))
        except Exception as err:
            self.emit(
                "fault",
                "Recognition stopped. Check Setup and memory. " + type(err).__name__,
            )
            self.quit.set()

    def run(self):
        import ctypes

        import numpy as np

        from . import win

        f9 = False
        decoder = None
        try:
            f9 = bool(win.user.RegisterHotKey(None, 82, 0x4000, win.const.VK_F9))
            if self.settings["hold"] and not f9:
                raise RuntimeError("F9 is busy. Switch to hands-free mode.")
            msg = win.wt.MSG()
            stream, name, rate, ch = open_stream(self.settings["mic"], self.audio_callback)
            slicer = VoiceTurns(rate, self.settings["pause"], self.settings["hold"])
            last_meter = 0.0
            last_audio = time.monotonic()
            with stream:
                self.emit("mic", (name, rate, ch, f9))
                decoder = threading.Thread(target=self.decode, daemon=True, name="Speech decoding")
                decoder.start()
                while not self.quit.is_set():
                    if f9:
                        while win.user.PeekMessageW(ctypes.byref(msg), None, 0x312, 0x312, 1):
                            pass
                        self.forced = win.held(win.const.VK_F9)
                    try:
                        at, data, held = self.chunks.get(timeout=0.04)
                    except queue.Empty:
                        if time.monotonic() - last_audio > 5.0:
                            raise RuntimeError("Windows stopped delivering microphone audio.")
                        continue
                    last_audio = time.monotonic()
                    if self.lost.is_set() or last_audio - at > 2.5:
                        self.lost.clear()
                        slicer.drop()
                        while True:
                            try:
                                self.chunks.get_nowait()
                            except queue.Empty:
                                break
                        self.emit(
                            "drop",
                            "The input stream skipped. No partial command will run.",
                        )
                        continue
                    x = slicer.mono(data)
                    if self.settings["echo"]:
                        x = self.player.reject(x, rate)
                    if at - last_meter > 0.065:
                        self.emit(
                            "meter",
                            min(1.0, float(np.sqrt(np.mean(x * x))) ** 0.5 * 2.8),
                        )
                        last_meter = at
                    self.submit(slicer.push(x, held))
        except Exception as e:
            if not self.quit.is_set():
                self.emit("fault", "Microphone unavailable. " + str(e)[:145])
        finally:
            self.quit.set()
            if f9:
                win.user.UnregisterHotKey(None, 82)
            if decoder is not None:
                decoder.join(0.35)


def worker(options, commands, events):
    private_env()

    def emit(tag, value=None):
        events.put((tag, value))

    player = Playback(emit, options["voice"])
    listener = None
    capture = None
    try:
        while True:
            command, data = commands.get()
            if command == "quit":
                return
            if command == "speak":
                player.say(data)
            if command == "interrupt":
                player.interrupt()
            if command == "start" and listener is None:
                listener = Listener(options, emit, player)
                listener.context = data
                capture = threading.Thread(target=listener.run, daemon=True, name="Microphone")
                capture.start()
            if command == "context" and listener:
                listener.context = data
            if command == "draft" and listener:
                listener.draft = bool(data)
    finally:
        if listener:
            listener.quit.set()
        player.interrupt()
        player.output.put(None)
        # Let PortAudio and the streaming resampler release their native buffers
        # before interpreter shutdown. The parent has a separate hard stop.
        if capture is not None:
            capture.join(0.6)
        player.thread.join(0.2)


class Voice:
    """Spawn only on explicit listening or spoken response. Termination also releases CUDA."""

    def __init__(self, notify):
        self.notify = notify
        self.proc = None
        self.serial = 0
        self.listening = False
        self.context = ""
        self.last = 0.0

    def send(self, command, data=None):
        if self.proc and self.proc.is_alive():
            self.commands.put((command, data))

    def start(self, options):
        self.last = time.monotonic()
        if self.proc and self.proc.is_alive():
            return
        ctx = multiprocessing.get_context("spawn")
        self.serial += 1
        token = self.serial
        self.commands = ctx.Queue()
        events = ctx.Queue()
        sub = ctx.Process(target=worker, args=(options, self.commands, events), daemon=True)
        self.proc = sub
        sub.start()

        def collect():
            while self.serial == token:
                try:
                    tag, value = events.get(timeout=0.25)
                except queue.Empty:
                    if not sub.is_alive() and self.serial == token:
                        self.notify(token, "fault", "Voice stopped. Try Listen again.")
                        return
                    continue
                except (EOFError, OSError, ValueError):
                    return
                if self.serial == token:
                    self.notify(token, tag, value)

        threading.Thread(target=collect, daemon=True).start()

    def listen(self, options):
        self.start(options)
        self.listening = True
        self.send("start", self.context)

    def stop(self):
        self.listening = False
        self.serial += 1
        self.send("quit")
        child = self.proc
        self.proc = None
        if not child:
            return

        def finish():
            child.join(1.0)
            if child.is_alive():
                child.terminate()
                child.join(2)

        threading.Thread(target=finish, daemon=True).start()
