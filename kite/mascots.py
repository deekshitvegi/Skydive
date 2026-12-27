"""Procedural mascot art. Every path and articulation lives here. No sprite sheets."""

from __future__ import annotations

import time
from functools import lru_cache
from math import cos, pi, sin

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QWidget

# Highlight, base, lower shadow, outline, accent
PALETTES = {
    "Kite": ("#94edff", "#49adff", "#4061d7", "#233a86", "#ffbf3f"),
    "Mochi": ("#fffaff", "#ffd8ee", "#e998c6", "#713f7c", "#d882ea"),
    "Maple": ("#ffd48c", "#ff9546", "#e35b3b", "#7d3939", "#3dbabb"),
    "Bean": ("#d6ffbc", "#86df94", "#39b197", "#155855", "#ffe384"),
    "Pip": ("#aebdff", "#697bdd", "#3f418e", "#292454", "#ffb445"),
    "Biscuit": ("#fff2b5", "#ffc577", "#df8b53", "#683841", "#f57958"),
}
NAMES = tuple(PALETTES)


def svg(name="Kite", mood="ready", t=0.0, level=0.0, glance=0.0, blink=False):
    """Return a vector frame in a 128-unit view box, time in seconds."""
    top, base, shade, ink, accent = PALETTES[name]
    cat = name in ("Kite", "Maple")
    hear = mood == "listening"
    talk = mood == "speaking"
    asleep = mood == "paused"
    working = mood == "thinking"
    wave = mood == "hello"
    bob = sin(t * pi * 1.4) * (1.1 if asleep else 2.0)
    tilt = (4.5 if hear else -3.5 if working else 0) + sin(t * 2.1) * 1.25
    flick = sin(t * 3.7) * 3 + (level * 10 if hear else 0)
    smile = mood in ("speaking", "hello", "happy")
    out = []

    def add(mark):
        out.append(mark)

    def path(d, fill, stroke=ink, width=2.4):
        add(f'<path d="{d}" fill="{fill}" stroke="{stroke}" stroke-width="{width}"/>')

    def oval(x, y, rx, ry, color, stroke="none", width=0):
        add(
            f'<ellipse cx="{x:.2f}" cy="{y:.2f}" rx="{rx:.2f}" ry="{ry:.2f}" fill="{color}" stroke="{stroke}" stroke-width="{width}"/>'
        )

    def group(value):
        add(f'<g transform="{value}">')

    def done():
        add("</g>")

    def pair(fn):
        for d in (1, -1):
            if d < 0:
                group("translate(128 0) scale(-1 1)")
            fn(d)
            if d < 0:
                done()

    add(f'''<svg xmlns="http://www.w3.org/2000/svg" width="128" height="128" viewBox="0 0 128 128" stroke-linecap="round" stroke-linejoin="round">
    <defs>
    <linearGradient id="fur" x1="0" x2="0.24" y1="0" y2="1">
      <stop offset="0" stop-color="{top}"/><stop offset=".52" stop-color="{base}"/><stop offset="1" stop-color="{shade}"/>
    </linearGradient>
    <linearGradient id="paws" x1="0" y1="0" x2=".66" y2="1">
      <stop offset="0" stop-color="{top}"/><stop offset="1" stop-color="{base}"/>
    </linearGradient>
    <linearGradient id="cream" x1="0" x2="0" y1="0" y2="1">
      <stop offset=".3" stop-color="#ffffff"/><stop offset="1" stop-color="#f5f0ff"/>
    </linearGradient>
    <linearGradient id="eye" x1="0" x2=".12" y1="0" y2="1">
      <stop offset=".25" stop-color="#142141"/><stop offset="1" stop-color="{ink}"/>
    </linearGradient>
    </defs>''')
    body = "url(#fur)"
    light = "url(#paws)"
    pale = "url(#cream)"
    group(f"translate(0 {bob:.2f}) rotate({tilt:.1f} 64 66)")
    # Tails swing independently of the head and paws.
    if name == "Kite":
        group(f"rotate({-7 * sin(t * 3):.2f} 78 94)")
        path("M77 91 C94 98 108 114 114 91", "none", ink, 4)
        path("M77 91 C94 98 108 114 114 91", "none", base, 1.8)
        path(
            "M113 91 Q103 81 102 88 L101 94 Q101 99 113 94 Q123 102 124 96 L124 89 Q123 85 113 91Z",
            accent,
            ink,
            1.9,
        )
        oval(113, 92, 3, 3.6, "#fff2a3", ink, 1.5)
        done()
    if name in ("Maple", "Biscuit"):
        group(f"rotate({-9 * sin(t * 4):.2f} 80 103)")
        if name == "Maple":
            path("M72 102 C94 108 91 80 117 79 C114 106 101 118 74 110 Z", body)
            path("M99 88 Q105 81 115 81 Q113 94 108 99 L106 92 L101 95 L102 89 Z", pale, "none")
        else:
            path("M82 107 Q104 115 111 100 C118 84 101 83 100 92 Q100 99 106 97 Q103 105 85 97Z", light)
        done()

    def foot(direction):
        group(f"rotate({14 + direction * 6 * sin(t * 3):.2f} 48 109)")
        oval(48, 109, 10, 7.2, accent if name == "Pip" else body, ink, 2.4)
        done()

    pair(foot)
    path("M36 79 C32 96 30 111 64 113 C98 111 96 96 92 79Z", body)
    oval(64, 97, 18, 14, pale)
    if name in ("Pip", "Maple", "Biscuit"):
        path("M41 84 Q61 98 85 85 L86 91 Q73 99 59 96 L49 106 L44 95 L40 94Z", accent, ink, 2)
        if name == "Biscuit":
            oval(65, 97, 5, 5, "#ffda70", ink, 1.7)
    # Each species has its own ear shape and outline.
    if name == "Mochi":

        def bunny(d):
            group(f"rotate({flick * d:.2f} 44 40)")
            path(
                "M30 47 C18 24 24 3 34 5 C43 5 53 27 50 43Z"
                if d > 0
                else "M28 48 C7 43 5 23 18 20 Q33 16 49 39Z",
                light,
            )
            path(
                "M36 41 Q24 11 34 12 Q43 15 44 39Z" if d > 0 else "M34 43 Q12 36 17 27 Q26 21 42 41Z",
                "#f08aa9",
                "none",
            )
            done()

        pair(bunny)
    elif cat:

        def ear(d):
            group(f"rotate({d * flick * 0.55:.2f} 40 36)")
            path(
                "M23 45 Q17 11 26 10 Q36 9 53 30 L53 50 Z"
                if name == "Maple"
                else "M26 45 Q23 10 35 13 Q45 15 55 33 L51 46 Z",
                body,
            )
            path(
                "M29 35 L27 19 Q28 17 44 31Z" if name == "Maple" else "M32 35 Q31 17 36 20 L47 32 Z",
                "#ffacb6",
                "none",
            )
            done()

        pair(ear)
    elif name == "Bean":
        group(f"rotate({flick * 1.8:.2f} 64 29)")
        path("M63 31 Q64 20 72 14", "none", ink, 3.2)
        path("M66 22 Q63 6 84 9 Q85 24 66 22Z", "#65d966")
        path("M63 25 Q49 27 47 14 Q63 12 63 25Z", "#b6f06e")
        done()
    elif name == "Pip":
        group(f"rotate({flick:.2f} 62 31)")
        path("M49 32 Q42 21 60 24 Q52 12 64 14 Q76 16 74 31Z", light)
        done()
    if name == "Kite":
        path(
            "M17 54 C30 23 49 27 64 26 C80 27 100 22 111 54 Q118 66 123 67 Q130 74 106 82 C96 92 82 94 64 94 C42 94 28 92 21 82 Q-3 75 5 67 Q10 65 17 54Z",
            body,
        )
        path(
            "M29 69 C26 43 48 33 64 49 C81 32 102 45 99 68 C98 86 82 90 64 90 C44 90 29 85 29 69Z",
            pale,
            "none",
        )
        # A four point blaze and one little light mark.
        path("M64 28 Q65 34 70 35 Q65 36 64 42 Q63 36 58 35 Q63 34 64 28Z", "#fff19b", "none")
        oval(54, 32, 2, 1.5, "#f7ffff")
    elif name == "Maple":
        path(
            "M21 57 Q23 23 64 24 Q105 23 107 57 L114 66 L108 68 L113 72 Q99 92 64 92 Q29 92 15 72 L20 68 L14 66Z",
            body,
        )
        path(
            "M21 61 Q44 48 64 68 Q86 48 107 61 L104 69 L109 72 Q95 90 64 90 Q33 90 19 72 L25 69Z",
            pale,
            "none",
        )
        path("M64 24 L56 33 L64 43 L72 33Z", "#ffe6be", "none")
    elif name == "Bean":
        path(
            "M18 60 C11 26 39 11 55 30 Q64 28 73 30 C90 11 118 26 110 60 Q121 95 64 94 Q7 95 18 60Z", body
        )
        oval(64, 74, 40, 17, "#edffd8")
        pair(lambda d: oval(28, 48, 4, 3, "#c3f8bb"))
    else:
        path(
            "M19 64 C16 36 36 24 64 24 C92 24 112 36 109 64 C110 88 87 94 64 94 C42 94 18 89 19 64Z", body
        )
        if name == "Pip":
            path(
                "M27 68 Q29 33 52 39 Q61 40 64 54 Q74 29 93 44 Q105 53 102 73 Q97 92 64 92 Q25 91 27 68Z",
                pale,
                "none",
            )
        if name == "Biscuit":

            def pup(d):
                group(f"rotate({d * flick:.1f} 29 39)")
                path("M34 29 Q19 27 10 51 C2 77 14 81 26 69 Q38 58 34 29Z", "#b86045")
                path("M25 38 Q18 44 15 56", "none", "#f7a773", 3.2)
                done()

            pair(pup)
            oval(64, 75, 21, 15, pale)
            path("M60 28 Q54 38 59 44 Q61 48 65 46 Q71 45 70 34 L67 26Z", pale, "none")
        if name == "Mochi":
            for a in range(5):
                group(f"rotate({a * 72} 94 39)")
                oval(94, 32, 4.5, 6, "#fff8ef", ink, 1.4)
                done()
            oval(94, 39, 4, 4, "#ffce62", ink, 1.2)
    # Eyes, mouth and paws respond to the same speech envelope.
    spread = 19 if name != "Bean" else 24
    ey = 60 if name != "Bean" else 51

    def eyes(d):
        x = 64 - spread
        oval(x - 6, ey + 10, 7, 3.8, "#ffa3ac")
        if asleep or blink or mood == "happy":
            height = 6 if asleep else -7
            path(f"M{x - 7} {ey + 2} q7 {height} 14 0", "none", "#1f294b", 3.4)
        else:
            x += max(-2, min(2, glance)) * d
            y = ey - (3 if working else 0)
            r = 8.7 if hear else 8
            oval(x, y, r, r + 1.5, "url(#eye)")
            oval(x + d * 2.4, y - 3.1, 3.1, 3.1, "white")
            oval(x - d * 2.9, y + 2, 1.3, 1.3, "#b4efff")
            if hear or working:
                path(f"M{x - 5} {y - 13} q4 -3 9 -1", "none", ink, 2)

    pair(eyes)
    if name in ("Maple", "Biscuit", "Kite"):
        path("M61 66 Q59 63 64 63 Q69 63 67 66 Q64 70 61 66Z", "#30223c", "none")
    if name == "Pip":
        h = 3 + level * 5 if talk else 0
        path(f"M54 69 Q64 57 74 69 Q64 {79 + h} 54 69Z", "#ffb63c", "#804326", 1.8)
    elif smile:
        amt = 9 + level * 8 if talk else 13
        path(f"M56 70 Q64 74 72 70 Q64 {70 + amt * 1.8:.2f} 56 70Z", "#5b2744", "#452446", 1.6)
        oval(64, 70 + amt * 0.69, 3.5, amt * 0.21, "#ff8695")
    elif working:
        oval(64, 72, 3, 3, ink)
    elif name == "Bean":
        path("M50 68 Q64 82 78 68", "none", ink, 2.8)
    else:
        path("M55 71 Q59 76 64 70 Q69 76 73 71", "none", ink, 2.5)

    def paw(d):
        raised = d < 0 and (wave or hear)
        if raised:
            group(f"translate(-6 0) rotate({10 * sin(t * 9) if wave else -6 - level * 6:.1f} 39 96)")
        elif working and d > 0:
            group("translate(19 -9) rotate(32 38 90)")
        else:
            group(f"rotate({(7 if d > 0 else 4) * sin(4 * t) + (-23 if asleep else 0):.1f} 41 91)")
        if raised:
            path("M43 95 C40 106 24 99 22 80 C21 66 36 64 40 78 Z", light)
            oval(31, 83, 4, 3.6, "#ffb7b4")
            for x, y in ((26, 78), (30, 75), (35, 77)):
                oval(x, y, 1.6, 1.9, "#ffe4e6")
        else:
            path("M43 84 Q50 91 42 101 Q34 110 25 103 Q19 94 32 86Z", light)
            oval(31, 94, 3, 2, "#ffffff")
        done()

    pair(paw)
    done()
    add("</svg>")
    return "".join(out)


def pixmap(name="Kite", size=100, mood="ready", **pose):
    pix = QPixmap(size, size)
    pix.fill(Qt.transparent)
    art = QSvgRenderer(svg(name, mood, **pose).encode("utf-8"))
    paint = QPainter(pix)
    paint.setRenderHint(QPainter.Antialiasing)
    art.render(paint, QRectF(0, 0, size, size))
    paint.end()
    return pix


@lru_cache(maxsize=12)
def icon(name="Kite", mood="ready"):
    ic = QIcon()
    for size in (16, 24, 32, 48, 64, 96, 128, 256):
        ic.addPixmap(pixmap(name, size, mood))
    return ic


class Buddy(QWidget):
    clicked = Signal()

    def __init__(self, name="Kite", size=80, parent=None):
        super().__init__(parent)
        self.name = name
        self.mood = "ready"
        self.level = 0
        self.last_blink = time.monotonic()
        self.setFixedSize(size, size)
        self.motion = True
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)

    def showEvent(self, e):
        if self.motion:
            self.timer.start(46)

    def hideEvent(self, e):
        self.timer.stop()

    def set_motion(self, active):
        self.motion = active
        if active and self.isVisible():
            self.timer.start(46)
        else:
            self.timer.stop()
        self.update()

    def paintEvent(self, e):
        t = time.monotonic() if self.motion else 0
        amplitude = 0.5 + 0.48 * sin(20 * t) * sin(t * 9) if self.mood == "speaking" else self.level
        look = sin(t * 2) * 2.2 if self.mood == "thinking" else 0.7 * cos(t * 1.4)
        blink = self.motion and t % 4.91 < 0.115
        scene = svg(self.name, self.mood, t, amplitude, look, blink)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        QSvgRenderer(scene.encode()).render(painter, QRectF(self.rect()))
        painter.end()
