"""Coordinate speech, one action worker, and the GUI without blocking the event loop."""

import os
import queue
import threading
import time
from collections import deque

from PySide6.QtCore import QObject, QTimer, Signal

from . import audio, language, settings, win
from .engine import Engine, Options, Reply, Request

LOCAL = {"compact", "expand", "pin", "list", "follow", "sound"}


class QueueWorker:
    """All automation elements and pattern objects stay on one COM thread."""

    def __init__(self, emit):
        self.tasks = queue.Queue()
        self.emit = emit
        self.closed = False
        threading.Thread(target=self.consume, daemon=True, name="Kite actions").start()

    def consume(self):
        while not self.closed:
            task = self.tasks.get()
            if task is None:
                return
            token, stop, engine, request, target, opts, point = task
            started = time.monotonic()

            def guard():
                if self.closed or stop.is_set() or win.held(119):
                    raise win.Cancelled()
                if time.monotonic() - started > 65:
                    raise win.Blocked("This request took too long and was stopped.")

            def send(tag, value):
                if not self.closed and not stop.is_set():
                    self.emit(token, tag, value)

            try:
                guard()
                reply = (
                    engine.mark(target, point, guard)
                    if point is not None
                    else engine.run(request, target, opts, guard, send)
                )
                guard()
            except win.Cancelled:
                reply = Reply("Stopped", "No further input will be sent.")
            except win.Blocked as err:
                reply = Reply("Paused", str(err), edit=request.text)
            except Exception as err:
                reply = Reply(
                    "Couldn’t verify the result",
                    "The app did not return a usable response. No retry. (" + type(err).__name__ + ")",
                    edit=request.text,
                )
            reply.duration = time.monotonic() - started
            send("reply", reply)
            del task, reply, request, engine

    def close(self):
        self.closed = True
        self.tasks.put(None)


class Session(QObject):
    changed = Signal(str, object)
    audio_event = Signal(int, str, object)
    action_event = Signal(int, str, object)

    def __init__(self, prefs):
        super().__init__()
        self.prefs = prefs
        self.audio_event.connect(self.hear)
        self.action_event.connect(self.receive)
        self.voice = audio.Voice(self.audio_event.emit)
        self.worker = QueueWorker(self.action_event.emit)
        self.engine = Engine()
        self.engine.brain.policy = prefs["vision"]
        self.stop_event = threading.Event()
        self.epoch = 0
        self.previous = None
        self.pin = None
        self.target = None
        self.turns = {}
        self.stream_id = 0
        self.last_final = 0
        self.ready = ""
        self.mic = ""
        self.busy = None
        self.pending = None
        self.draft = None
        self.started = 0.0
        self.queue = deque()
        self.accepting = True
        self.speaking = False
        self.recognizing = False
        self.recording = False
        self.status = ""
        self.more = None
        self.history = deque(maxlen=5000)
        self.f8 = False
        self.closing = False
        self.last_refresh = 0.0
        self.last_stats = 0.0
        self.clock = QTimer(self)
        self.clock.timeout.connect(self.poll)
        self.clock.start(32)

    def announce(self, tag, value=None):
        self.changed.emit(tag, value)

    def reply(self, heading, content, edit=""):
        self.announce("reply", Reply(heading, content, edit=edit))

    def follow(self, force=False):
        try:
            if self.pin and win.resolve(self.pin.hwnd, True) != self.pin:
                self.pin = None
                self.announce("note", "The pinned window closed. Following the active app.")
            if self.pin:
                new = self.pin
            else:
                self.previous = win.front(self.previous)
                new = self.previous
            if force or self.target != new:
                self.target = new
                self.announce("target", new)
            context = ("youtube" if new.name == "YouTube" else new.app) if new else ""
            if self.voice.context != context:
                self.voice.context = context
                self.voice.send("context", context)
        except Exception:
            if self.target:
                self.target = None
                self.announce("target", None)

    def select(self, w):
        if self.busy or self.pending or self.draft:
            self.abort()
            self.reply("Target changed", "I cleared the outstanding request.")
        self.pin = w
        self.follow(True)

    def stats(self):
        sub = self.voice.proc
        self.engine.brain.reap()
        if (
            sub
            and not self.voice.listening
            and not self.speaking
            and time.monotonic() - self.voice.last > 12
        ):
            self.voice.stop()
        memory = [
            settings.working_set(pid)
            for pid in (os.getpid(), sub.pid if sub else None, self.engine.brain.pid)
        ]
        while self.history and self.history[0] < time.monotonic() - 60:
            self.history.popleft()
        self.announce("stats", (memory, len(self.history)))

    def poll(self):
        down = win.held(119)
        if down and not self.f8:
            self.stop()
        self.f8 = down
        t = time.monotonic()
        if t - self.last_refresh > 0.22:
            self.follow()
            self.last_refresh = t
            if not self.busy and (
                (self.pending and t > self.pending.deadline) or (self.draft and t > self.draft.until)
            ):
                self.abort()
                self.reply("Request expired", "The target is no longer armed. Start a new request.")
            if self.more and t > self.more[1] and not self.recognizing and not self.recording:
                pending = self.more[0]
                self.more = None
                self.reply("Missing a detail", "Finish the command or edit the transcript.", pending)
            if self.busy and t - self.started > 68:
                self.abort()
                self.reply("Request timed out", "No more input will be sent.")
        if t - self.last_stats > 1.25:
            self.stats()
            self.last_stats = t

    def set_listening(self, value):
        if not value:
            self.voice.stop()
            self.mic = self.ready = ""
            self.recognizing = self.recording = self.speaking = False
            self.turns.clear()
            self.more = None
            self.last_final = self.stream_id = 0
            self.announce("meter", 0.0)
            self.announce("voice", False)
            return
        if self.voice.listening or self.closing:
            return
        self.follow()
        try:
            self.voice.listen(self.prefs)
            self.voice.send("draft", self.draft is not None)
            self.announce("voice", True)
        except Exception as e:
            self.set_listening(False)
            self.reply(
                "Couldn’t start voice", "Check the local speech installation. " + type(e).__name__
            )

    def toggle(self):
        if self.voice.listening:
            self.set_listening(False)
            self.queue.clear()
        else:
            self.set_listening(True)

    def speak(self, phrase):
        if (
            not phrase
            or self.prefs["voice"] == "Off"
            or self.closing
            or self.recording
            or self.recognizing
        ):
            return
        try:
            self.voice.start(self.prefs)
            self.voice.send("speak", phrase)
        except Exception:
            self.announce("note", "Audio output is unavailable.")

    def hear(self, serial, tag, data):
        if self.closing or serial != self.voice.serial:
            return
        if tag == "fault":
            self.set_listening(False)
            self.abort()
            self.reply("Voice stopped", str(data))
        elif tag == "ready":
            self.ready = data
            self.announce("voice", self.voice.listening)
        elif tag == "mic":
            name, rate, ch, f9 = data
            self.mic = (
                f"{name}  ·  {rate // 1000} kHz  ·  {ch} channel"
                + ("s" if ch > 1 else "")
                + ("  ·  F9" if f9 else "")
            )
            self.announce("voice", self.voice.listening)
        elif tag == "meter":
            self.announce("meter", data)
        elif tag == "play":
            self.speaking = bool(data)
            self.announce("pose")
        elif tag in ("drop", "too_long", "speaker_error"):
            if tag != "speaker_error":
                self.recognizing = self.recording = False
                self.more = None
            self.announce(
                "note", str(data) if tag != "too_long" else "That phrase was too long. Nothing ran."
            )
        elif tag == "speech":
            self.recording = True
            self.stream_id = data
            self.follow()
            self.turns[data] = self.target
            self.turns = {k: v for k, v in self.turns.items() if k > data - 8}
            self.announce("pose")
        elif tag in ("decoding", "quiet"):
            if data == self.stream_id:
                self.recording = False
                self.recognizing = tag == "decoding"
            if tag == "quiet":
                self.turns.pop(data, None)
                self.announce("clear_partial")
            self.announce("pose")
        elif tag in ("partial", "final"):
            idx, words, ok, alt, wait = data
            if idx <= self.last_final:
                return
            if tag == "partial":
                if self.stream_id == idx and words:
                    self.announce("partial", words)
                return
            self.last_final = idx
            if self.stream_id == idx:
                self.recognizing = self.recording = False
            self.announce("pose")
            self.announce("clear_partial")
            target = self.turns.pop(idx, self.target)
            if not words or not self.accepting:
                return
            if self.more:
                prefix, end, confident, first_target = self.more
                self.more = None
                if (
                    time.monotonic() <= end
                    and language.direct(words).verb == "unknown"
                    and target == first_target
                ):
                    words = prefix.rstrip(",.!?") + " " + words
                    ok = ok and confident
            self.announce("heard", (words, wait))
            if not self.draft and language.incomplete(words) and not self.pending:
                self.more = (words, time.monotonic() + 4.8, ok, target)
                self.reply("Go on…", "I’m waiting for the rest of the command.", words)
                return
            self.submit(Request(words, "voice", ok, alt), target)

    def apply(self, prefs):
        was_listening = self.voice.listening
        changed = any(
            self.prefs[k] != prefs[k] for k in ("mic", "words", "voice", "pause", "hold", "echo")
        )
        if self.pending or self.draft or self.busy:
            self.abort()
            self.reply("Settings changed", "I cleared the outstanding request.")
        if changed:
            self.set_listening(False)
        self.prefs = prefs
        self.engine.brain.policy = prefs["vision"]
        if prefs["vision"] != "auto":
            self.engine.brain.stop()
        try:
            settings.save(prefs)
        except OSError:
            self.announce("note", "Your changes will last until you quit.")
        self.announce("prefs", prefs)
        if changed and was_listening:
            self.set_listening(True)

    def submit(self, request, active=None, point=None):
        if self.closing or win.held(119):
            return
        intent = request.action or language.parse(request.text)[0]
        if point is None and intent.verb in ("cancel", "stop", "mute"):
            if intent.verb == "stop":
                self.stop()
            else:
                self.abort()
                if intent.verb == "mute":
                    self.set_listening(False)
                self.reply(
                    "Microphone off" if intent.verb == "mute" else "Cancelled",
                    "No further actions will run.",
                )
            return
        if point is None and intent.verb in LOCAL and not self.draft:
            if request.confidence:
                self.announce("local", intent)
            return
        if self.busy:
            if (
                request.source == "voice"
                and len(self.queue) < 2
                and not self.pending
                and not self.draft
                and intent.verb not in ("yes", "close_tab")
            ):
                self.queue.append((request, active, time.monotonic()))
                self.announce("note", "Finishing the previous request")
            else:
                self.announce("note", "An action is in progress. Use Cancel to interrupt.")
            return
        if request.source != "voice" and not active:
            self.follow()
            active = self.target
        self.voice.send("interrupt")
        self.more = None
        self.pending = self.draft = None
        self.busy = request
        self.started = time.monotonic()
        self.epoch += 1
        self.status = "Checking the target"
        self.announce("busy", request)
        opts = Options(self.prefs["speed"], self.prefs["system"], self.prefs["review"], self.pin)
        self.worker.tasks.put((self.epoch, self.stop_event, self.engine, request, active, opts, point))

    def receive(self, token, tag, data):
        if self.closing or token != self.epoch or not self.busy:
            return
        if tag == "click":
            self.history.append(time.monotonic())
        if tag == "status":
            self.status = data
        if tag != "reply":
            self.announce(tag, data)
            return
        source = self.busy.source
        self.busy = None
        self.status = ""
        self.pending, self.draft = data.confirm, data.draft
        self.voice.send("draft", self.draft is not None)
        if data.target and not self.pin and not data.target.minimized:
            self.previous = data.target
        if data.confirm or data.draft:
            self.queue.clear()
        self.follow()
        self.announce("reply", data)
        if self.queue:
            request, active, at = self.queue.popleft()
            if time.monotonic() - at < 4.5 and active == self.target:
                self.submit(request, active)
                return
            self.queue.clear()
            self.announce("note", "Skipped an old request after the app or timing changed.")
        if source == "voice" and data.speech and not self.closing and self.voice.listening:
            self.speak(data.speech)

    def abort(self):
        self.epoch += 1
        self.stop_event.set()
        self.stop_event = threading.Event()
        self.voice.send("interrupt")
        self.voice.send("draft", False)
        self.queue.clear()
        self.pending = self.draft = self.busy = self.more = None
        self.status = ""
        old = self.engine
        self.engine = Engine()
        self.engine.brain.policy = self.prefs["vision"]
        old.brain.stop(final=True)
        self.announce("clear")

    def stop(self):
        self.set_listening(False)
        self.abort()
        self.pin = None
        self.announce("stop")
        self.reply("Stopped", "Microphone, preview and local models are off.")

    def close(self):
        if self.closing:
            return
        self.closing = True
        self.clock.stop()
        self.worker.close()
        self.stop_event.set()
        self.voice.stop()
        self.engine.brain.stop(final=True)
