"""Settings are explicit. Only the Listen control can start a microphone."""

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QLineEdit,
    QStackedWidget,
    QWidget,
)

from . import audio, settings
from .design import GRAY, WHITE, button, column, row, text
from .paths import ART


class Preferences(QDialog):
    preview_voice = Signal(str)

    def __init__(self, parent, current):
        super().__init__(parent)
        self.setWindowTitle("Kite settings")
        self.setFixedWidth(450)
        self.inputs = {}
        self.vals = current.copy()
        root = column(self, 20, 13)
        root.addWidget(text("Settings", 21, weight=650))
        stack = QStackedWidget()
        tabs = row()
        self.nav = QButtonGroup(self)
        pages = []
        for num, name in enumerate(("Voice", "Controls", "Companion")):
            b = button(name, kind="nav", height=34)
            b.setCheckable(True)
            self.nav.addButton(b, num)
            tabs.addWidget(b, 1)
            page = QWidget()
            stack.addWidget(page)
            pages.append(column(page, (0, 1, 0, 1), 10))
        self.nav.idClicked.connect(stack.setCurrentIndex)
        self.nav.button(0).setChecked(True)
        root.addLayout(tabs)
        root.addWidget(stack)
        voice, controls, companions = pages

        def choice(section, key, name, values):
            section.addWidget(text(name, 13, GRAY, 600))
            w = QComboBox()
            w.setAccessibleName(name)
            for value, label in values:
                w.addItem(label, value)
            w.setCurrentIndex(max(0, w.findData(self.vals[key])))
            self.inputs[key] = w
            section.addWidget(w)

        def check(section, key, label):
            b = QCheckBox(label)
            b.setChecked(self.vals[key])
            self.inputs[key] = b
            section.addWidget(b)

        def note(section, content):
            w = text(content, 13, GRAY)
            w.setWordWrap(True)
            section.addWidget(w)

        try:
            devices = [(d[1], d[1]) for d in audio.inputs()]
        except Exception:
            devices = []
        chosen = current["mic"]
        if chosen and not any(value == chosen for value, _ in devices):
            devices.append((chosen, chosen + "  (unavailable)"))
        choice(voice, "mic", "Microphone", [(None, "Windows default")] + devices)
        choice(
            voice,
            "pause",
            "Finish a phrase after",
            [
                (480, "A quick pause  ·  0.48 seconds"),
                (670, "A natural pause  ·  0.67 seconds"),
                (960, "A longer pause  ·  0.96 seconds"),
                (1350, "Extra time  ·  1.35 seconds"),
            ],
        )
        check(voice, "hold", "Listen only while I hold F9")
        check(voice, "echo", "Reduce echoes from Kite’s replies")
        voice.addWidget(text("Words and names to recognize", 13, GRAY, 600))
        self.words = QLineEdit(self.vals["words"])
        self.words.setObjectName("prefs")
        self.words.setAccessibleName("Extra words for speech recognition")
        self.words.setPlaceholderText("Separate names with commas")
        self.words.setMaxLength(240)
        voice.addWidget(self.words)
        choice(voice, "voice", "Spoken replies", [(v, v) for v in ("Kite", "Windows", "Off")])
        note(
            voice,
            "Kite listens continuously once you select Listen. Hold F9 during a longer instruction to keep it together.",
        )
        voice.addStretch()

        choice(
            controls,
            "speed",
            "Time between steps",
            [
                ("Steady", "Steady   ·   140 ms"),
                ("Fast", "Fast   ·   48 ms"),
                ("Turbo", "Turbo   ·   12 ms"),
            ],
        )
        choice(
            controls,
            "system",
            "How to click",
            [
                (False, "Kite pointer   ·   leave my mouse alone"),
                (True, "System mouse   ·   ask before using it"),
            ],
        )
        check(controls, "review", "Review every action before running it")
        choice(
            controls,
            "vision",
            "Local vision model",
            [
                ("auto", "Unload after 40 seconds idle"),
                ("once", "Unload after each answer"),
                ("off", "Off   ·   controls and voice still work"),
            ],
        )
        note(
            controls,
            "Screen questions use a single image of the current display. Pin an app to limit the image to that window. The live preview is optional.",
        )
        note(
            controls,
            "Press F8 to stop listening, clear requests and stop screen capture. Kite never presses Send after drafting text.",
        )
        controls.addStretch()

        self.pet_buttons = QButtonGroup(self)
        companions.addWidget(text("Choose a companion", 16, weight=600))
        for start in (0, 3):
            grid = row(gap=10)
            for index in range(start, start + 3):
                name = settings.PETS[index]
                layout = column(gap=2)
                opt = button(" ", name, kind="pet", height=99)
                opt.setIcon(QIcon(str(ART / (name + "-icon.webp"))))
                opt.setIconSize(QSize(89, 89))
                opt.setCheckable(True)
                opt.setChecked(self.vals["pet"] == name)
                self.pet_buttons.addButton(opt, index)
                layout.addWidget(opt)
                layout.addWidget(text(name, 14, GRAY, 500), 0, Qt.AlignHCenter)
                grid.addLayout(layout, 1)
            companions.addLayout(grid)
        note(
            companions,
            "Click the companion in Mini mode to return to the full panel. Drag it to move the controls.",
        )
        companions.addStretch()
        bottom = row()
        dismiss = button("Cancel", height=37)
        dismiss.clicked.connect(self.reject)
        apply = button("Apply", symbol="ok", kind="main", color=WHITE, height=37)
        apply.clicked.connect(self.accept)
        bottom.addStretch()
        bottom.addWidget(dismiss)
        bottom.addWidget(apply)
        root.addLayout(bottom)

    def values(self):
        result = self.vals.copy()
        for key, w in self.inputs.items():
            result[key] = w.currentData() if isinstance(w, QComboBox) else w.isChecked()
        result["words"] = self.words.text().strip()
        result["pet"] = settings.PETS[self.pet_buttons.checkedId()]
        return settings.checked(result)
