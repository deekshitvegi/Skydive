"""A single app capture or display snapshot. Pixels stay local and expire with the request."""

import asyncio
import base64
import ctypes as c
import io
import json
import os
import secrets
import socket
import struct
import subprocess
import threading
import time
from ctypes import wintypes as wt
from urllib.error import URLError
from urllib.request import ProxyHandler, Request, build_opener

from PIL import Image, ImageChops, ImageGrab

from . import win
from .paths import DATA, gpu_memory
from .win import Blocked, Cancelled

gdi = c.windll.gdi32
H = wt.HANDLE
P = c.c_void_p
create = win.bind(gdi, "CreateCompatibleDC", H, H)
dib = win.bind(gdi, "CreateDIBSection", H, H, P, wt.DWORD, c.POINTER(P), H, wt.DWORD)
select = win.bind(gdi, "SelectObject", H, H, H)
release = win.bind(gdi, "DeleteObject", wt.BOOL, H)
close = win.bind(gdi, "DeleteDC", wt.BOOL, H)
paint = win.bind(win.user, "PrintWindow", wt.BOOL, wt.HWND, H, wt.UINT)


def capture(w):
    rect = w.box()
    width, height = rect[2:]
    info = struct.pack("<IiiHHIIiiII", 40, width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
    dc = create(None)
    img = former = None
    raw = P()
    try:
        img = dib(dc, info, 0, c.byref(raw), None, 0)
        if not dc or not img or not raw:
            raise Blocked("This app cannot be previewed.")
        former = select(dc, img)
        if not paint(w.hwnd, dc, 3):
            raise Blocked("This app refused the preview.")
        gdi.GdiFlush()
        view = Image.frombytes(
            "RGB", (width, height), c.string_at(raw, width * height * 4), "raw", "BGRX"
        )
    finally:
        if former:
            select(dc, former)
        if img:
            release(img)
        if dc:
            close(dc)
    if w.box() != rect:
        raise Blocked("Window moved while reading it.")
    return view


def display(w):
    mon = (
        win.api.MonitorFromWindow(w.hwnd, 2)
        if w and not w.minimized
        else win.api.MonitorFromPoint(win.gui.GetCursorPos(), 2)
    )
    return ImageGrab.grab(bbox=tuple(win.api.GetMonitorInfo(mon)["Monitor"]), all_screens=True)


def change(before, after):
    if before.size != after.size:
        return True
    sample = (268, 188)
    diff = ImageChops.difference(before.resize(sample), after.resize(sample)).convert("L")
    return sum(diff.histogram()[18:]) > 6


def clip(w, point):
    x, y = point
    return capture(w).crop((x - 31, y - 21, x + 31, y + 21)).convert("L").resize((12, 8)).tobytes()


def same_patch(before, after):
    return sum(abs(a - b) for a, b in zip(before, after, strict=True)) / max(len(before), 1) < 9


def read_words(frame):
    async def local():
        from winrt.windows.graphics.imaging import BitmapPixelFormat, SoftwareBitmap
        from winrt.windows.media.ocr import OcrEngine
        from winrt.windows.storage.streams import DataWriter

        engine = OcrEngine.try_create_from_user_profile_languages()
        if not engine:
            return []
        scaled = frame.copy()
        scaled.thumbnail((1920, 1440))
        factor = frame.width / scaled.width
        stream = DataWriter()
        stream.write_bytes(scaled.convert("RGBA").tobytes("raw", "BGRA"))
        bitmap = SoftwareBitmap.create_copy_from_buffer(
            stream.detach_buffer(), BitmapPixelFormat.BGRA8, scaled.width, scaled.height
        )
        result = await engine.recognize_async(bitmap)
        out = []
        for line in result.lines:
            boxes = [w.bounding_rect for w in line.words]
            if not boxes:
                continue
            x = (min(b.x for b in boxes) + max(b.x + b.width for b in boxes)) / 2
            y = (min(b.y for b in boxes) + max(b.y + b.height for b in boxes)) / 2
            out.append((line.text, (round(x * factor), round(y * factor))))
            if len(boxes) > 1:
                for item, b in zip(line.words, boxes, strict=True):
                    out.append(
                        (
                            item.text,
                            (
                                round((b.x + b.width / 2) * factor),
                                round((b.y + b.height / 2) * factor),
                            ),
                        )
                    )
        return out

    try:
        return asyncio.run(local())
    except (ImportError, OSError, RuntimeError):
        return []


def image_url(photo):
    small = photo.copy()
    small.thumbnail((1424, 1088))
    stream = io.BytesIO()
    small.save(stream, "JPEG", quality=91, subsampling=0)
    return "data:image/jpeg;base64," + base64.b64encode(stream.getvalue()).decode("ascii")


class LocalModel:
    def __init__(self):
        self.session = None
        self.transport = build_opener(ProxyHandler({}))
        self.serial = threading.Lock()
        self.last = 0.0
        self.policy = "auto"
        self.expired = False
        self.disabled = threading.Event()

    @property
    def pid(self):
        p = self.session
        return p.pid if p is not None and p.poll() is None else None

    def rpc(self, path, data=None, timeout=38):
        req = Request(
            self.endpoint + path,
            headers={
                "Content-Type": "application/json",
                "Authorization": "Bearer " + self.token,
            },
            data=json.dumps(data).encode("utf8") if data is not None else None,
        )
        with self.transport.open(req, timeout=timeout) as res:
            return json.load(res)

    def start(self, guard):
        if not all((DATA / f).is_file() for f in ("Qwen3.5-4B-Q4_K_M.gguf", "mmproj-F16.gguf")):
            raise Blocked("Vision isn’t installed. Run Setup.cmd to enable screen questions.")
        free = gpu_memory()
        options = [
            DATA / "cuda" / "llama-server.exe",
            DATA / "runtime" / "llama-server.exe",
        ]
        for path in options:
            guard()
            if self.disabled.is_set():
                raise Cancelled()
            if not path.is_file():
                continue
            try:
                raw = subprocess.check_output(
                    [path, "--list-devices"],
                    stderr=subprocess.STDOUT,
                    timeout=10,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                ).decode(errors="ignore")
                ids = [
                    line.split(":", 1)[0].strip()
                    for line in raw.splitlines()
                    if "NVIDIA" in line and ("CUDA" in line or "Vulkan" in line)
                ]
                if not ids and path.parent.name == "cuda":
                    continue
                if ids and 0 < free < 2150:
                    raise Blocked("The GPU is busy. Controls and dictation still work.")
                dev = ids[0] if ids else "none"
                layers = 0 if not ids else 99 if free >= 4150 else max(1, min(26, (free - 1450) // 85))
                self.token = secrets.token_urlsafe(36)
                with socket.socket() as port_socket:
                    port_socket.bind(("127.0.0.1", 0))
                    port = port_socket.getsockname()[1]
                self.endpoint = f"http://127.0.0.1:{port}"
                args = [
                    path,
                    "-m",
                    DATA / "Qwen3.5-4B-Q4_K_M.gguf",
                    "--mmproj",
                    DATA / "mmproj-F16.gguf",
                    "--device",
                    dev,
                    "-ngl",
                    str(layers),
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(port),
                    "-c",
                    "4096",
                    "-np",
                    "1",
                    "-t",
                    "5",
                    "--offline",
                    "--alias",
                    "local",
                    "--no-agent",
                    "--no-slots",
                    "--no-ui",
                    "--no-warmup",
                    "--log-disable",
                    "--poll",
                    "0",
                    "--reasoning",
                    "off",
                    "--image-max-tokens",
                    "1250",
                    "--cache-ram",
                    "0",
                    "--flash-attn",
                    "on",
                    "-ub",
                    "256",
                ]
                if layers == 99:
                    args += ["--load-mode", "none", "--no-host"]
                env = {k: v for k, v in os.environ.items() if not k.startswith("LLAMA_")}
                env["LLAMA_API_KEY"] = self.token
                guard()
                self.session = subprocess.Popen(
                    args,
                    cwd=path.parent,
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
                deadline = time.monotonic() + 55
                while self.pid and time.monotonic() < deadline:
                    guard()
                    if self.disabled.is_set():
                        raise Cancelled()
                    try:
                        if self.rpc("/health", timeout=0.4).get("status") == "ok":
                            return
                    except (OSError, URLError):
                        pass
                    time.sleep(0.1)
            except (OSError, subprocess.SubprocessError):
                pass
            except (Cancelled, Blocked):
                self.stop()
                raise
            self.stop()
        raise Blocked("Vision could not start. Check the downloaded runtime and available memory.")

    def ask(self, prompt, request, photo, guard, notify, structured=False):
        if self.policy == "off":
            raise Blocked("Vision is off. Turn it on in Settings for this request.")
        with self.serial:
            guard()
            try:
                if not self.pid:
                    notify("Loading local vision")
                    self.start(guard)
                guard()
                content = []
                if photo is not None:
                    content.append({"type": "image_url", "image_url": {"url": image_url(photo)}})
                content.append({"type": "text", "text": request})
                notify("Reading your screen" if photo else "Understanding your request")
                body = {
                    "model": "local",
                    "temperature": 0,
                    "seed": 49,
                    "max_tokens": 180,
                    "chat_template_kwargs": {"enable_thinking": False},
                    "messages": [
                        {"role": "system", "content": prompt},
                        {"role": "user", "content": content},
                    ],
                }
                if structured:
                    body["response_format"] = {"type": "json_object"}
                out = self.rpc("/v1/chat/completions", body)["choices"][0]["message"]["content"].strip()
                guard()
                return json.loads(out) if structured else out
            except (OSError, URLError, ValueError, KeyError, IndexError) as error:
                self.stop()
                raise Blocked("Couldn’t verify a local model response. No action was taken.") from error
            finally:
                self.last = time.monotonic()
                if self.policy != "auto":
                    self.stop()

    def reap(self):
        if self.pid and not self.serial.locked() and time.monotonic() - self.last > 40:
            self.stop()

    def stop(self, final=False):
        if final:
            self.disabled.set()
        proc = self.session
        self.session = None
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(1.2)
            except subprocess.TimeoutExpired:
                proc.kill()
