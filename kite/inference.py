"""Local vision model. One session, no public listener, log, tools or remote inference."""

import base64
import json
import os
import secrets
import socket
import subprocess
import threading
import time
from io import BytesIO
from pathlib import Path
from urllib.request import ProxyHandler, Request, build_opener

from PIL import Image

ROOT = Path(__file__).resolve().parents[1] / ".runtime"
CREATE_NO_WINDOW = subprocess.CREATE_NO_WINDOW


def available():
    try:
        line = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
            timeout=3,
            creationflags=CREATE_NO_WINDOW,
            stderr=subprocess.DEVNULL,
        ).splitlines()[0]
        return int(line)
    except Exception:
        return 0


def image_for_request(pic, max_side=1000):
    if max(pic.size) > max_side:
        ratio = max_side / max(pic.size)
        pic = pic.resize(tuple(max(1, round(v * ratio)) for v in pic.size), Image.Resampling.BILINEAR)
    out = BytesIO()
    pic.save(out, "JPEG", quality=92, subsampling=0)
    return "data:image/jpeg;base64," + base64.b64encode(out.getbuffer()).decode("ascii")


class Vision:
    def __init__(self):
        self.proc = None
        self.opener = build_opener(ProxyHandler({}))
        self.lock = threading.Lock()
        self.token = secrets.token_urlsafe(32)
        self.stopped = threading.Event()
        self.ready = False
        self.last_time = None
        self.last_use = 0

    def call(self, route, data=None, timeout=40):
        req = Request(
            self.url + route,
            data=json.dumps(data).encode() if data is not None else None,
            headers={"Authorization": "Bearer " + self.token, "Content-Type": "application/json"},
        )
        with self.opener.open(req, timeout=timeout) as res:
            return json.load(res)

    def load(self, backend="cuda", layers=None, verbose=False):
        if self.stopped.is_set():
            raise InterruptedError
        exe = ROOT / ("cuda" if backend == "cuda" else "runtime") / "llama-server.exe"
        devices = subprocess.check_output(
            [exe, "--list-devices"], stderr=subprocess.STDOUT, timeout=12, creationflags=CREATE_NO_WINDOW
        ).decode(errors="replace")
        lines = [
            line.strip()
            for line in devices.splitlines()
            if "NVIDIA" in line and ("CUDA" in line or "Vulkan" in line)
        ]
        device = lines[0].split(":")[0] if lines and backend != "cpu" else "none"
        if not lines and backend == "cuda":
            raise RuntimeError("No CUDA device")
        if layers is None:
            mb = available()
            if not mb or device == "none":
                layers = 0
                device = "none"
            elif mb < 2200:
                raise RuntimeError("Insufficient video memory")
            elif mb < 4200:
                layers = max(1, min(25, (mb - 1450) // 87))
            else:
                layers = 99
        self.device = device
        self.backend = backend
        self.layers = layers
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        self.url = "http://127.0.0.1:" + str(port)
        args = [
            exe,
            "-m",
            ROOT / "Qwen3.5-4B-Q4_K_M.gguf",
            "--mmproj",
            ROOT / "mmproj-F16.gguf",
            "--device",
            device,
            "-ngl",
            str(layers),
            "-c",
            "4096",
            "-np",
            "1",
            "-t",
            "6",
            "--no-ui",
            "--no-slots",
            "--no-agent",
            "--offline",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--reasoning",
            "off",
            "--cache-ram",
            "0",
            "--no-warmup",
            "--alias",
            "kite",
            "--image-max-tokens",
            "1152",
            "--flash-attn",
            "on",
            "--poll",
            "0",
        ]
        if layers == 99 and backend == "cuda":
            # Do not keep the full mapped checkpoint resident alongside the GPU copy.
            args += ["--load-mode", "none", "--no-host", "-ub", "256"]
        if not verbose:
            args += ["--log-disable"]
        env = {k: v for k, v in os.environ.items() if not k.startswith("LLAMA_ARG_")}
        env["LLAMA_API_KEY"] = self.token
        self.proc = subprocess.Popen(
            args,
            cwd=exe.parent,
            creationflags=CREATE_NO_WINDOW,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=None if verbose else subprocess.DEVNULL,
            stderr=None if verbose else subprocess.DEVNULL,
        )
        until = time.monotonic() + 65
        try:
            while not self.stopped.is_set() and time.monotonic() < until:
                if self.proc.poll() is not None:
                    raise RuntimeError("Model process exited")
                try:
                    if self.call("/health", timeout=0.35).get("status") == "ok":
                        self.call("/v1/models", timeout=2)
                        self.ready = True
                        return (
                            "CPU" if device == "none" else ("CUDA" if backend == "cuda" else "Vulkan")
                        ) + (" + CPU" if 0 < layers < 99 else "")
                except OSError:
                    pass
                self.stopped.wait(0.08)
            raise TimeoutError("Startup timed out")
        except BaseException:
            self._unload()
            raise

    def start(self, backend="cuda"):
        for mode in dict.fromkeys([backend, "runtime"]):
            if self.stopped.is_set():
                raise InterruptedError
            try:
                return self.load(mode)
            except Exception:
                self._unload()
        raise RuntimeError("Vision offline. Close other GPU apps to free memory, then retry.")

    def ask(self, instructions, query, picture=None, structured=True, tokens=150, side=1000, stop=None):
        if not self.ready or self.stopped.is_set():
            raise RuntimeError("Vision is not ready.")
        parts = []
        if picture is not None:
            parts.append({"type": "image_url", "image_url": {"url": image_for_request(picture, side)}})
        parts.append({"type": "text", "text": query})
        payload = {
            "model": "kite",
            "messages": [{"role": "system", "content": instructions}, {"role": "user", "content": parts}],
            "temperature": 0,
            "seed": 83,
            "max_tokens": tokens,
            "cache_prompt": True,
            "chat_template_kwargs": {"enable_thinking": False},
        }
        if structured:
            payload["response_format"] = {"type": "json_object"}
        with self.lock:
            if self.stopped.is_set() or (stop and stop.is_set()):
                raise InterruptedError
            res = self.call("/v1/chat/completions", payload)
            self.last_time = res.get("timings", {})
            self.last_use = time.monotonic()
            text = res["choices"][0]["message"]["content"].strip()
            if res["choices"][0]["finish_reason"] == "length" and structured:
                raise ValueError("Incomplete response")
            return text

    def warm(self):
        self.ask(
            "Read the color. Return just the color.",
            "What color is this image?",
            Image.new("RGB", (416, 256), "blue"),
            False,
            3,
        )

    def _unload(self):
        self.ready = False
        proc = self.proc
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(3)
            except subprocess.TimeoutExpired:
                proc.kill()

    def stop(self):
        self.stopped.set()
        self._unload()
