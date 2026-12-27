"""Isolated, stoppable voice session. Release CUDA, audio handles and model memory on Stop."""

import multiprocessing as mp
import queue
import time

from .windows import run_thread


def worker(channel, commands):
    from .replies import Speaker
    from .speech import Ear, Listening
    from .utterance import vocabulary

    speaker = Speaker(lambda tag, data: channel.put((tag, data)))
    ear = Ear()
    stream = None
    speaking_in = False
    suppress = True
    detailed = False

    def announce(tag, payload):
        nonlocal speaking_in
        if tag == "start":
            speaking_in = True
            speaker.interrupt()
        elif tag in ("decoding", "noise", "drop", "overlong"):
            speaking_in = False
        if tag in ("partial", "final"):
            token, result = payload
            if suppress and speaker.echo.repeated(result.text):
                if tag == "final":
                    channel.put(("noise", token))
                return
            payload = (token, result.text, result.certain, result.seconds)
            if detailed:
                payload += (result.alternative,)
        channel.put((tag, payload))

    try:
        while True:
            op, value = commands.get()
            if op == "quit":
                break
            if op == "native":
                speaker.native = bool(value)
            if op == "vocabulary":
                context, custom = value
                ear.terms = vocabulary(context, custom)
            if op == "listen":
                detailed = len(value) > 4
                dev, pause, suppress, play = value[:4]
                hold_only = value[4] if detailed else False
                if stream:
                    stream.stop()
                stream = Listening(ear, announce, speaker.echo.filter if suppress else None, dev, pause)
                stream.hold_only = hold_only
                stream.shortcuts = detailed
                stream.start()
                if play:
                    speaker.warm()
            if op == "say" and not speaking_in:
                speaker.say(value)
            if op == "silence":
                speaker.interrupt()
    finally:
        if stream:
            stream.stop()
            stream.join()
        speaker.close()


class VoiceHost:
    def __init__(self, callback):
        self.callback = callback
        self.proc = None
        self.serial = 0
        self.listening = False
        self.last_use = 0
        self.native = False
        self.context = ""
        self.custom = ""
        self.hold_only = False

    def ensure(self):
        if self.proc and self.proc.is_alive():
            return
        self.serial += 1
        ctx = mp.get_context("spawn")
        channel = ctx.Queue()
        self.commands = ctx.Queue()
        self.proc = ctx.Process(target=worker, args=(channel, self.commands), daemon=True)
        self.proc.start()
        self.commands.put(("native", self.native))
        self.last_use = time.monotonic()

        def pump(serial, p):
            while self.serial == serial:
                try:
                    tag, value = channel.get(timeout=0.3)
                    if serial == self.serial:
                        self.callback(serial, tag, value)
                except queue.Empty:
                    if not p.is_alive():
                        if self.serial == serial:
                            self.callback(serial, "fault", "Voice stopped. Select Listen to restart it.")
                        return
                except (OSError, EOFError, ValueError, RuntimeError):
                    return

        run_thread(pump, self.serial, self.proc)

    def listen(self, dev, pause, suppress, replies):
        self.ensure()
        self.listening = True
        self.commands.put(("vocabulary", (self.context, self.custom)))
        self.commands.put(("listen", (dev, pause, suppress, replies, self.hold_only)))

    def set_context(self, name):
        if name == self.context:
            return
        self.context = name
        if self.listening and self.proc and self.proc.is_alive():
            self.commands.put(("vocabulary", (self.context, self.custom)))

    def speak(self, message):
        self.ensure()
        self.last_use = time.monotonic()
        self.commands.put(("say", message))

    def silence(self):
        if self.proc and self.proc.is_alive():
            self.commands.put(("silence", None))

    def stop(self):
        self.listening = False
        self.serial += 1
        if self.proc:
            proc = self.proc
            self.proc = None
            self.commands.put(("quit", None))

            def release():
                proc.join(1.1)
                if proc.is_alive():
                    proc.terminate()
                    proc.join(2)

            run_thread(release)
