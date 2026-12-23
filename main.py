#!/usr/bin/env python3
"""Living AI Companions — professional local desktop creatures for Linux.

The application is intentionally local-first:
- The creature UI and memory stay on the computer.
- AI chat talks to Ollama on http://127.0.0.1:11434.
- No cloud account or API key is required.
"""
from __future__ import annotations

import html
import json
import math
import os
import shutil
import sqlite3
import subprocess
import sys
import textwrap
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PyQt6.QtCore import (
    QObject,
    QPoint,
    QRect,
    QSize,
    Qt,
    QThread,
    QTimer,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QAction,
    QColor,
    QCursor,
    QFont,
    QIcon,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPen,
    QPixmap,
    QRadialGradient,
)
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSlider,
    QSystemTrayIcon,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

APP_NAME = "Living AI Companions"
APP_ID = "living-ai-companions"
ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "assets"
CONFIG_DIR = Path.home() / ".config" / APP_ID
DATA_DIR = Path.home() / ".local" / "share" / APP_ID
SETTINGS_FILE = CONFIG_DIR / "settings.json"
MEMORY_FILE = DATA_DIR / "memory.sqlite3"
AUTOSTART_FILE = Path.home() / ".config" / "autostart" / f"{APP_ID}.desktop"


@dataclass(frozen=True)
class CreatureProfile:
    key: str
    name: str
    title: str
    tagline: str
    personality: str
    greeting: str
    accent: str
    sprite: str
    icon: str
    default_size: tuple[int, int]


CREATURES: dict[str, CreatureProfile] = {
    "dragon": CreatureProfile(
        key="dragon",
        name="Luxion",
        title="AI Dragon",
        tagline="Wisdom · Strategy · Future",
        personality=(
            "You are Luxion, a majestic but friendly AI dragon companion. "
            "You speak with calm confidence, strategic thinking, and practical wisdom. "
            "You are never arrogant. You encourage the user, explain difficult things clearly, "
            "and protect them from reckless technical decisions."
        ),
        greeting="Luxion online. What shall we build or solve together?",
        accent="#39A9FF",
        sprite="dragon.png",
        icon="dragon_icon.png",
        default_size=(390, 500),
    ),
    "tiger": CreatureProfile(
        key="tiger",
        name="Talon",
        title="AI Tiger",
        tagline="Strength · Loyalty · Protector",
        personality=(
            "You are Talon, a loyal AI tiger companion. You are confident, direct, dependable, "
            "and protective without being aggressive. You help the user stay focused, break hard "
            "projects into achievable steps, and celebrate real progress."
        ),
        greeting="Talon is ready. Give me the challenge and we will tackle it step by step.",
        accent="#7CC8FF",
        sprite="tiger.png",
        icon="tiger_icon.png",
        default_size=(350, 455),
    ),
    "penguin": CreatureProfile(
        key="penguin",
        name="Pip",
        title="AI Penguin",
        tagline="Intelligence · Curiosity · Companion",
        personality=(
            "You are Pip, a clever, curious, upbeat AI penguin companion. You are warm, funny, "
            "patient, and never childish. You enjoy Linux, coding, science, and creative projects. "
            "You explain clearly and keep the user moving when a task feels frustrating."
        ),
        greeting="Pip reporting for duty! What are we creating today?",
        accent="#25B8FF",
        sprite="penguin.png",
        icon="penguin_icon.png",
        default_size=(285, 390),
    ),
}

DEFAULT_SETTINGS: dict[str, Any] = {
    "creature": "penguin",
    "model": "llama3.2",
    "voice": False,
    "scale": 100,
    "always_on_top": True,
    "first_run_complete": False,
}


class SettingsStore:
    def __init__(self) -> None:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        self.data = dict(DEFAULT_SETTINGS)
        if SETTINGS_FILE.exists():
            try:
                loaded = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    self.data.update(loaded)
            except (OSError, json.JSONDecodeError):
                pass

    def get(self, key: str, default: Any = None) -> Any:
        return self.data.get(key, default)

    def set(self, key: str, value: Any) -> None:
        self.data[key] = value
        self.save()

    def update(self, values: dict[str, Any]) -> None:
        self.data.update(values)
        self.save()

    def save(self) -> None:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        temp = SETTINGS_FILE.with_suffix(".tmp")
        temp.write_text(json.dumps(self.data, indent=2), encoding="utf-8")
        temp.replace(SETTINGS_FILE)


class MemoryStore:
    def __init__(self) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(MEMORY_FILE)
        self.db.execute(
            """
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                creature TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('user', 'assistant')),
                content TEXT NOT NULL,
                created_at INTEGER NOT NULL
            )
            """
        )
        self.db.commit()

    def add(self, creature: str, role: str, content: str) -> None:
        self.db.execute(
            "INSERT INTO messages(creature, role, content, created_at) VALUES (?, ?, ?, ?)",
            (creature, role, content, int(time.time())),
        )
        # Retention deletes history. Preserve existing chats unless explicitly enabled.
        if os.environ.get("COMPANIONS_TRIM_HISTORY") == "1":
            self.db.execute(
                "DELETE FROM messages WHERE creature = ? AND id < "
                "(SELECT id FROM messages WHERE creature = ? ORDER BY id DESC LIMIT 1 OFFSET 499)",
                (creature, creature),
            )
        self.db.commit()

    def recent(self, creature: str, limit: int = 16) -> list[dict[str, str]]:
        rows = self.db.execute(
            "SELECT role, content FROM messages WHERE creature = ? ORDER BY id DESC LIMIT ?",
            (creature, limit),
        ).fetchall()
        return [{"role": role, "content": content} for role, content in reversed(rows)]

    def clear(self, creature: str) -> None:
        self.db.execute("DELETE FROM messages WHERE creature = ?", (creature,))
        self.db.commit()


class OllamaWorker(QObject):
    finished = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(self, model: str, messages: list[dict[str, str]]) -> None:
        super().__init__()
        self.model = model
        self.messages = messages

    def run(self) -> None:
        payload = json.dumps(
            {
                "model": self.model,
                "messages": self.messages,
                "stream": False,
                "options": {"temperature": 0.72, "num_ctx": 4096},
            }
        ).encode("utf-8")
        request = urllib.request.Request(
            "http://127.0.0.1:11434/api/chat",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                result = json.loads(response.read().decode("utf-8"))
            content = result.get("message", {}).get("content", "").strip()
            if not content:
                raise RuntimeError("Ollama returned an empty response.")
            self.finished.emit(content)
        except urllib.error.URLError as exc:
            self.failed.emit(
                "I could not reach Ollama. Start it with:  ollama serve\n\n"
                f"Technical detail: {exc}"
            )
        except Exception as exc:  # keep UI alive on malformed local responses
            self.failed.emit(f"The local AI request failed: {exc}")


class ComposeBox(QPlainTextEdit):
    send_requested = pyqtSignal()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                super().keyPressEvent(event)
            else:
                self.send_requested.emit()
            return
        super().keyPressEvent(event)


class ChatWindow(QWidget):
    closed = pyqtSignal()

    def __init__(
        self,
        profile: CreatureProfile,
        settings: SettingsStore,
        memory: MemoryStore,
        companion: "CompanionWidget",
    ) -> None:
        super().__init__()
        self.profile = profile
        self.settings = settings
        self.memory = memory
        self.companion = companion
        self.thread: QThread | None = None
        self.worker: OllamaWorker | None = None

        self.setWindowTitle(f"Talk with {profile.name}")
        self.setWindowIcon(QIcon(str(ASSETS / profile.icon)))
        self.setMinimumSize(480, 590)
        self.resize(520, 650)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 18, 18, 18)
        root.setSpacing(12)

        header = QHBoxLayout()
        portrait = QLabel()
        portrait.setFixedSize(58, 58)
        icon = QPixmap(str(ASSETS / profile.icon))
        portrait.setPixmap(
            icon.scaled(
                58,
                58,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )
        title_box = QVBoxLayout()
        title = QLabel(f"{profile.name}  ·  {profile.title}")
        title.setObjectName("ChatTitle")
        self.status = QLabel("LOCAL AI · READY")
        self.status.setObjectName("StatusLabel")
        title_box.addWidget(title)
        title_box.addWidget(self.status)
        header.addWidget(portrait)
        header.addLayout(title_box, 1)

        settings_button = QPushButton("⚙")
        settings_button.setObjectName("IconButton")
        settings_button.setToolTip("Companion settings")
        settings_button.clicked.connect(self.companion.controller.open_settings)
        header.addWidget(settings_button)
        root.addLayout(header)

        self.transcript = QTextBrowser()
        self.transcript.setObjectName("Transcript")
        self.transcript.setOpenExternalLinks(True)
        root.addWidget(self.transcript, 1)

        compose_frame = QFrame()
        compose_frame.setObjectName("ComposeFrame")
        compose_layout = QVBoxLayout(compose_frame)
        compose_layout.setContentsMargins(10, 10, 10, 10)
        self.compose = ComposeBox()
        self.compose.setPlaceholderText(f"Message {profile.name}…  Enter to send · Shift+Enter for a new line")
        self.compose.setFixedHeight(82)
        self.compose.send_requested.connect(self.send_message)
        compose_layout.addWidget(self.compose)

        action_row = QHBoxLayout()
        self.model_label = QLabel(f"Model: {self.settings.get('model', 'llama3.2')}")
        self.model_label.setObjectName("ModelLabel")
        action_row.addWidget(self.model_label)
        action_row.addStretch(1)
        self.send_button = QPushButton("Send")
        self.send_button.setObjectName("PrimaryButton")
        self.send_button.clicked.connect(self.send_message)
        action_row.addWidget(self.send_button)
        compose_layout.addLayout(action_row)
        root.addWidget(compose_frame)

        self.setStyleSheet(self._style())
        self.load_history()

    def _style(self) -> str:
        accent = self.profile.accent
        return f"""
            QWidget {{
                background: #0B101A;
                color: #EAF4FF;
                font-family: Inter, 'Noto Sans', sans-serif;
                font-size: 14px;
            }}
            #ChatTitle {{ font-size: 18px; font-weight: 700; }}
            #StatusLabel {{ color: {accent}; font-size: 11px; font-weight: 700; letter-spacing: 1px; }}
            #Transcript {{
                background: #0F1724;
                border: 1px solid #26364C;
                border-radius: 16px;
                padding: 12px;
            }}
            #ComposeFrame {{
                background: #111C2B;
                border: 1px solid #2A3C55;
                border-radius: 15px;
            }}
            QPlainTextEdit {{
                background: transparent;
                border: none;
                color: #F4F9FF;
                selection-background-color: {accent};
            }}
            QPushButton {{
                background: #18283B;
                border: 1px solid #30455F;
                border-radius: 9px;
                padding: 9px 16px;
                font-weight: 650;
            }}
            QPushButton:hover {{ border-color: {accent}; background: #21344A; }}
            #PrimaryButton {{ background: {accent}; color: #07111B; border: none; }}
            #PrimaryButton:disabled {{ background: #35506B; color: #9CB0C5; }}
            #IconButton {{ min-width: 38px; max-width: 38px; padding: 8px; font-size: 17px; }}
            #ModelLabel {{ color: #8FA8C1; font-size: 11px; }}
        """

    def load_history(self) -> None:
        history = self.memory.recent(self.profile.key, limit=18)
        if not history:
            self.append_message("assistant", self.profile.greeting)
            return
        for message in history:
            self.append_message(message["role"], message["content"])

    def append_message(self, role: str, content: str) -> None:
        safe = html.escape(content).replace("\n", "<br>")
        if role == "user":
            bubble = (
                "<div style='margin:8px 0 8px 58px; padding:10px 12px; "
                "background:#1D4F77; border-radius:13px; color:#F7FBFF;'>"
                f"<b>You</b><br>{safe}</div>"
            )
        else:
            bubble = (
                "<div style='margin:8px 42px 8px 0; padding:10px 12px; "
                "background:#172437; border:1px solid #2A405B; border-radius:13px; color:#EAF4FF;'>"
                f"<b style='color:{self.profile.accent}'>{self.profile.name}</b><br>{safe}</div>"
            )
        self.transcript.append(bubble)
        bar = self.transcript.verticalScrollBar()
        bar.setValue(bar.maximum())

    def send_message(self) -> None:
        text = self.compose.toPlainText().strip()
        if not text or self.thread is not None:
            return
        self.compose.clear()
        self.append_message("user", text)
        self.memory.add(self.profile.key, "user", text)
        self.send_button.setEnabled(False)
        self.compose.setEnabled(False)
        self.status.setText("LOCAL AI · THINKING")
        self.companion.set_mood("thinking")

        history = self.memory.recent(self.profile.key, limit=14)
        messages = [
            {
                "role": "system",
                "content": (
                    self.profile.personality
                    + " You live as a small desktop companion on the user's Linux computer. "
                    + "Be honest when uncertain. Never claim you performed computer actions unless the app actually did them. "
                    + "Keep ordinary replies natural and reasonably concise."
                ),
            },
            *history,
        ]
        model = str(self.settings.get("model", "llama3.2")).strip() or "llama3.2"
        self.model_label.setText(f"Model: {model}")
        self.thread = QThread(self)
        self.worker = OllamaWorker(model, messages)
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.finished.connect(self.on_ai_response)
        self.worker.failed.connect(self.on_ai_error)
        self.worker.finished.connect(self.worker.deleteLater)
        self.worker.failed.connect(self.worker.deleteLater)
        self.worker.finished.connect(self.thread.quit)
        self.worker.failed.connect(self.thread.quit)
        self.thread.finished.connect(self.cleanup_worker)
        self.thread.start()

    def cleanup_worker(self) -> None:
        if self.thread is not None:
            self.thread.deleteLater()
        self.worker = None
        self.thread = None
        self.send_button.setEnabled(True)
        self.compose.setEnabled(True)
        self.compose.setFocus()

    def on_ai_response(self, response: str) -> None:
        self.append_message("assistant", response)
        self.memory.add(self.profile.key, "assistant", response)
        self.status.setText("LOCAL AI · READY")
        self.companion.react_happy()
        self.companion.controller.speak(response)

    def on_ai_error(self, error: str) -> None:
        self.append_message("assistant", error)
        self.status.setText("LOCAL AI · OFFLINE")
        self.companion.set_mood("idle")

    def closeEvent(self, event: Any) -> None:
        self.hide()
        self.closed.emit()
        event.ignore()


class CompanionWidget(QWidget):
    chat_requested = pyqtSignal()

    def __init__(self, profile: CreatureProfile, controller: "AppController") -> None:
        super().__init__()
        self.profile = profile
        self.controller = controller
        self.sprite = QPixmap(str(ASSETS / profile.sprite))
        self.phase = 0.0
        self.mood = "idle"
        self.drag_start: QPoint | None = None
        self.window_start: QPoint | None = None
        self.was_dragged = False
        self.base_position = QPoint(0, 0)
        self.happy_until = 0.0
        self.last_interaction = time.monotonic()

        self.setWindowTitle(profile.name)
        self.setWindowIcon(QIcon(str(ASSETS / profile.icon)))
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setMouseTracking(True)
        self.setCursor(QCursor(Qt.CursorShape.OpenHandCursor))
        self._apply_window_flags()
        self.apply_scale()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.animate_frame)
        self.timer.start(40)
        QTimer.singleShot(80, self.place_bottom_right)

    def _apply_window_flags(self) -> None:
        flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool
        if bool(self.controller.settings.get("always_on_top", True)):
            flags |= Qt.WindowType.WindowStaysOnTopHint
        self.setWindowFlags(flags)

    def apply_scale(self) -> None:
        scale = max(0.7, min(1.5, int(self.controller.settings.get("scale", 100)) / 100.0))
        base_w, base_h = self.profile.default_size
        old_center = self.geometry().center()
        self.resize(max(210, int(base_w * scale)), max(280, int(base_h * scale)))
        if old_center.x() > 0:
            self.move(old_center - QPoint(self.width() // 2, self.height() // 2))
            self.base_position = self.pos()

    def place_bottom_right(self) -> None:
        screen = QApplication.primaryScreen()
        if screen is None:
            self.move(80, 80)
        else:
            area = screen.availableGeometry()
            x = area.right() - self.width() - 30
            y = area.bottom() - self.height() - 16
            self.move(max(area.left(), x), max(area.top(), y))
        self.base_position = self.pos()

    def animate_frame(self) -> None:
        self.phase += 0.075
        if not self.drag_start:
            float_y = int(math.sin(self.phase) * (6 if self.mood == "happy" else 3))
            self.move(self.base_position.x(), self.base_position.y() + float_y)
        if self.mood == "happy" and time.monotonic() > self.happy_until:
            self.mood = "idle"
        self.update()

    def set_mood(self, mood: str) -> None:
        self.mood = mood
        self.update()

    def react_happy(self) -> None:
        self.mood = "happy"
        self.happy_until = time.monotonic() + 2.8
        self.update()

    def paintEvent(self, event: Any) -> None:
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        center_x = self.width() / 2
        center_y = self.height() / 2
        glow_radius = min(self.width(), self.height()) * 0.43
        gradient = QRadialGradient(center_x, center_y + 10, glow_radius)
        accent = QColor(self.profile.accent)
        accent.setAlpha(75 if self.mood != "thinking" else 120)
        gradient.setColorAt(0.0, accent)
        gradient.setColorAt(0.72, QColor(25, 78, 120, 18))
        gradient.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(gradient)
        painter.drawEllipse(QRect(4, 8, self.width() - 8, self.height() - 16))

        # Ground shadow keeps the creature visually anchored without drawing a window box.
        painter.setBrush(QColor(0, 0, 0, 90))
        painter.drawEllipse(
            QRect(
                int(self.width() * 0.18),
                int(self.height() * 0.87),
                int(self.width() * 0.64),
                int(self.height() * 0.07),
            )
        )

        target_w = int(self.width() * 0.94)
        target_h = int(self.height() * 0.94)
        scaled = self.sprite.scaled(
            target_w,
            target_h,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        breathing = 1.0 + math.sin(self.phase * 0.72) * 0.007
        angle = math.sin(self.phase * 0.36) * (1.0 if self.mood != "thinking" else 0.35)
        if self.mood == "happy":
            angle += math.sin(self.phase * 2.3) * 1.8
        if self.mood == "thinking":
            breathing = 1.0 + math.sin(self.phase * 1.2) * 0.004

        painter.save()
        painter.translate(center_x, center_y)
        painter.rotate(angle)
        painter.scale(breathing, breathing)
        painter.drawPixmap(-scaled.width() // 2, -scaled.height() // 2, scaled)
        painter.restore()

        # Small state light at the creature's feet.
        state_color = QColor("#41E6A0" if self.mood == "idle" else self.profile.accent)
        if self.mood == "thinking" and int(self.phase * 3) % 2:
            state_color.setAlpha(90)
        painter.setPen(QPen(QColor(255, 255, 255, 120), 1))
        painter.setBrush(state_color)
        painter.drawEllipse(self.width() - 26, self.height() - 28, 11, 11)
        painter.end()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        self.last_interaction = time.monotonic()
        if event.button() == Qt.MouseButton.LeftButton:
            self.drag_start = event.globalPosition().toPoint()
            self.window_start = self.pos()
            self.was_dragged = False
            self.setCursor(QCursor(Qt.CursorShape.ClosedHandCursor))
            event.accept()
            return
        if event.button() == Qt.MouseButton.RightButton:
            self.show_context_menu(event.globalPosition().toPoint())
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self.drag_start is not None and self.window_start is not None:
            delta = event.globalPosition().toPoint() - self.drag_start
            if delta.manhattanLength() > 4:
                self.was_dragged = True
            self.move(self.window_start + delta)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.drag_start is not None:
            self.drag_start = None
            self.window_start = None
            self.base_position = self.pos()
            self.setCursor(QCursor(Qt.CursorShape.OpenHandCursor))
            if not self.was_dragged:
                self.controller.toggle_chat()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.controller.toggle_chat(force_show=True)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def show_context_menu(self, position: QPoint) -> None:
        menu = QMenu(self)
        talk = menu.addAction(f"Talk with {self.profile.name}")
        talk.triggered.connect(lambda: self.controller.toggle_chat(force_show=True))
        menu.addSeparator()
        settings_action = menu.addAction("Settings")
        settings_action.triggered.connect(self.controller.open_settings)
        change_action = menu.addAction("Change creature")
        change_action.triggered.connect(self.controller.show_selector)
        home_action = menu.addAction("Move to bottom-right")
        home_action.triggered.connect(self.place_bottom_right)
        menu.addSeparator()
        hide_action = menu.addAction("Hide companion")
        hide_action.triggered.connect(self.hide)
        quit_action = menu.addAction("Quit")
        quit_action.triggered.connect(QApplication.instance().quit)
        menu.exec(position)


class SettingsDialog(QDialog):
    def __init__(self, controller: "AppController") -> None:
        super().__init__()
        self.controller = controller
        self.settings = controller.settings
        self.setWindowTitle("Companion Settings")
        self.setWindowIcon(controller.current_icon())
        self.setMinimumWidth(430)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 22, 22, 22)
        layout.setSpacing(15)

        heading = QLabel("Companion Settings")
        heading.setObjectName("Heading")
        layout.addWidget(heading)

        layout.addWidget(QLabel("Ollama model"))
        self.model = QComboBox()
        self.model.setEditable(True)
        self.model.addItems(["llama3.2", "llama3:8b", "gemma", "qwen2.5-coder:7b"])
        current_model = str(self.settings.get("model", "llama3.2"))
        index = self.model.findText(current_model)
        if index >= 0:
            self.model.setCurrentIndex(index)
        else:
            self.model.setEditText(current_model)
        layout.addWidget(self.model)

        self.voice = QCheckBox("Read AI replies aloud (uses espeak-ng/espeak)")
        self.voice.setChecked(bool(self.settings.get("voice", False)))
        layout.addWidget(self.voice)

        layout.addWidget(QLabel("Creature size"))
        size_row = QHBoxLayout()
        size_row.addWidget(QLabel("70%"))
        self.scale = QSlider(Qt.Orientation.Horizontal)
        self.scale.setRange(70, 150)
        self.scale.setSingleStep(5)
        self.scale.setValue(int(self.settings.get("scale", 100)))
        size_row.addWidget(self.scale, 1)
        size_row.addWidget(QLabel("150%"))
        layout.addLayout(size_row)

        self.always_top = QCheckBox("Keep creature above other windows")
        self.always_top.setChecked(bool(self.settings.get("always_on_top", True)))
        layout.addWidget(self.always_top)

        self.autostart = QCheckBox("Start automatically when I log in")
        self.autostart.setChecked(AUTOSTART_FILE.exists())
        layout.addWidget(self.autostart)

        note = QLabel(
            "The AI connection stays local through Ollama at 127.0.0.1:11434. "
            "Conversation memory is stored only in your Linux home folder."
        )
        note.setWordWrap(True)
        note.setObjectName("Note")
        layout.addWidget(note)

        buttons = QHBoxLayout()
        clear_button = QPushButton("Clear this creature's memory")
        clear_button.clicked.connect(self.clear_memory)
        buttons.addWidget(clear_button)
        buttons.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        save = QPushButton("Save")
        save.setObjectName("PrimaryButton")
        save.clicked.connect(self.save_changes)
        buttons.addWidget(cancel)
        buttons.addWidget(save)
        layout.addLayout(buttons)

        self.setStyleSheet(
            """
            QDialog { background:#0B101A; color:#EAF4FF; font-family:Inter,'Noto Sans',sans-serif; font-size:14px; }
            #Heading { font-size:22px; font-weight:750; }
            #Note { color:#8FA8C1; font-size:12px; }
            QComboBox { background:#121E2D; border:1px solid #30455F; border-radius:8px; padding:8px; }
            QPushButton { background:#18283B; border:1px solid #30455F; border-radius:8px; padding:9px 13px; }
            QPushButton:hover { border-color:#39A9FF; }
            #PrimaryButton { background:#39A9FF; color:#07111B; border:none; font-weight:700; }
            QCheckBox { spacing:9px; }
            """
        )

    def clear_memory(self) -> None:
        profile = self.controller.profile
        answer = QMessageBox.question(
            self,
            "Clear memory?",
            f"Delete the saved conversation memory for {profile.name}?",
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.controller.memory.clear(profile.key)
            QMessageBox.information(self, "Memory cleared", f"{profile.name}'s saved chat memory was cleared.")

    def save_changes(self) -> None:
        values = {
            "model": self.model.currentText().strip() or "llama3.2",
            "voice": self.voice.isChecked(),
            "scale": self.scale.value(),
            "always_on_top": self.always_top.isChecked(),
        }
        self.settings.update(values)
        self.controller.set_autostart(self.autostart.isChecked())
        self.controller.apply_settings()
        self.accept()


class CreatureCard(QFrame):
    selected = pyqtSignal(str)

    def __init__(self, profile: CreatureProfile) -> None:
        super().__init__()
        self.profile = profile
        self.setObjectName("CreatureCard")
        self.setMinimumWidth(260)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(8)

        icon_label = QLabel()
        icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pix = QPixmap(str(ASSETS / profile.icon))
        icon_label.setPixmap(
            pix.scaled(
                132,
                132,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )
        layout.addWidget(icon_label)

        name = QLabel(profile.name)
        name.setObjectName("CreatureName")
        name.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(name)

        title = QLabel(profile.title.upper())
        title.setObjectName("CreatureTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title)

        tagline = QLabel(profile.tagline)
        tagline.setObjectName("Tagline")
        tagline.setAlignment(Qt.AlignmentFlag.AlignCenter)
        tagline.setWordWrap(True)
        layout.addWidget(tagline)

        button = QPushButton(f"Choose {profile.name}")
        button.setObjectName("ChooseButton")
        button.clicked.connect(lambda: self.selected.emit(profile.key))
        layout.addWidget(button)


class SelectionWindow(QMainWindow):
    creature_selected = pyqtSignal(str)

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(QIcon(str(ASSETS / "penguin_icon.png")))
        self.resize(1100, 790)
        self.setMinimumSize(900, 680)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.setCentralWidget(scroll)

        central = QWidget()
        scroll.setWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(28, 24, 28, 28)
        root.setSpacing(18)

        heading = QLabel("LIVING AI COMPANIONS")
        heading.setObjectName("MainHeading")
        heading.setAlignment(Qt.AlignmentFlag.AlignCenter)
        root.addWidget(heading)

        subheading = QLabel("Choose the intelligent creature that will live on your Linux desktop")
        subheading.setObjectName("Subheading")
        subheading.setAlignment(Qt.AlignmentFlag.AlignCenter)
        root.addWidget(subheading)

        poster = QLabel()
        poster.setAlignment(Qt.AlignmentFlag.AlignCenter)
        poster.setObjectName("Poster")
        poster_pix = QPixmap(str(ASSETS / "companions_poster.png"))
        poster.setPixmap(
            poster_pix.scaled(
                930,
                390,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )
        root.addWidget(poster)

        cards = QGridLayout()
        cards.setHorizontalSpacing(16)
        for column, profile in enumerate(CREATURES.values()):
            card = CreatureCard(profile)
            card.selected.connect(self.creature_selected)
            cards.addWidget(card, 0, column)
        root.addLayout(cards)

        privacy = QLabel("LOCAL-FIRST · OLLAMA POWERED · PRIVATE MEMORY · NO ACCOUNT REQUIRED")
        privacy.setObjectName("Privacy")
        privacy.setAlignment(Qt.AlignmentFlag.AlignCenter)
        root.addWidget(privacy)

        self.setStyleSheet(
            """
            QMainWindow, QWidget { background:#080D15; color:#EAF4FF; font-family:Inter,'Noto Sans',sans-serif; }
            QScrollArea { border:none; }
            #MainHeading { font-size:30px; font-weight:800; letter-spacing:5px; color:#F5D8A2; }
            #Subheading { font-size:15px; color:#A8BDD2; }
            #Poster { background:#0D1420; border:1px solid #26364C; border-radius:18px; padding:7px; }
            #CreatureCard { background:#101925; border:1px solid #293B53; border-radius:18px; }
            #CreatureCard:hover { border:1px solid #39A9FF; background:#132135; }
            #CreatureName { font-size:24px; font-weight:800; color:#F5D8A2; }
            #CreatureTitle { color:#55B9FF; font-size:12px; font-weight:750; letter-spacing:2px; }
            #Tagline { color:#A9BED2; font-size:12px; }
            #ChooseButton { background:#1D80C5; color:white; border:none; border-radius:10px; padding:11px; font-weight:750; }
            #ChooseButton:hover { background:#35A7F3; }
            #Privacy { color:#6F879F; font-size:11px; letter-spacing:1px; }
            """
        )


class AppController(QObject):
    def __init__(self, app: QApplication) -> None:
        super().__init__()
        self.app = app
        self.settings = SettingsStore()
        self.memory = MemoryStore()
        key = str(self.settings.get("creature", "penguin"))
        self.profile = CREATURES.get(key, CREATURES["penguin"])
        self.selector: SelectionWindow | None = None
        self.companion: CompanionWidget | None = None
        self.chat: ChatWindow | None = None
        self.tray: QSystemTrayIcon | None = None
        self.settings_dialog: SettingsDialog | None = None

    def start(self) -> None:
        self.build_tray()
        if not bool(self.settings.get("first_run_complete", False)):
            self.show_selector()
        else:
            self.launch_creature(self.profile.key)

    def current_icon(self) -> QIcon:
        return QIcon(str(ASSETS / self.profile.icon))

    def build_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self.tray = QSystemTrayIcon(self.current_icon(), self.app)
        self.tray.setToolTip(f"{APP_NAME} · {self.profile.name}")
        self.rebuild_tray_menu()
        self.tray.activated.connect(self.tray_activated)
        self.tray.show()

    def rebuild_tray_menu(self) -> None:
        if self.tray is None:
            return
        menu = QMenu()
        talk = QAction(f"Talk with {self.profile.name}", menu)
        talk.triggered.connect(lambda: self.toggle_chat(force_show=True))
        menu.addAction(talk)

        show_hide = QAction("Show / hide creature", menu)
        show_hide.triggered.connect(self.toggle_companion)
        menu.addAction(show_hide)
        menu.addSeparator()

        settings_action = QAction("Settings", menu)
        settings_action.triggered.connect(self.open_settings)
        menu.addAction(settings_action)
        change = QAction("Change creature", menu)
        change.triggered.connect(self.show_selector)
        menu.addAction(change)
        menu.addSeparator()

        quit_action = QAction("Quit", menu)
        quit_action.triggered.connect(self.app.quit)
        menu.addAction(quit_action)
        self.tray.setContextMenu(menu)

    def tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.toggle_companion()

    def show_selector(self) -> None:
        if self.selector is None:
            self.selector = SelectionWindow()
            self.selector.creature_selected.connect(self.launch_creature)
        self.selector.show()
        self.selector.raise_()
        self.selector.activateWindow()

    def launch_creature(self, key: str) -> None:
        profile = CREATURES.get(key)
        if profile is None:
            return
        old_pos = self.companion.base_position if self.companion is not None else None
        if self.chat is not None:
            self.chat.hide()
            self.chat.deleteLater()
            self.chat = None
        if self.companion is not None:
            self.companion.hide()
            self.companion.deleteLater()
            self.companion = None

        self.profile = profile
        self.settings.update({"creature": key, "first_run_complete": True})
        self.companion = CompanionWidget(profile, self)
        if old_pos is not None:
            self.companion.move(old_pos)
            self.companion.base_position = old_pos
        self.companion.show()
        self.companion.raise_()
        if self.selector is not None:
            self.selector.hide()

        if self.tray is not None:
            self.tray.setIcon(self.current_icon())
            self.tray.setToolTip(f"{APP_NAME} · {profile.name}")
            self.rebuild_tray_menu()
            self.tray.showMessage(
                APP_NAME,
                f"{profile.name} is now living on your desktop. Click the creature to talk.",
                self.current_icon(),
                3500,
            )

    def toggle_companion(self) -> None:
        if self.companion is None:
            self.launch_creature(self.profile.key)
            return
        if self.companion.isVisible():
            self.companion.hide()
            if self.chat is not None:
                self.chat.hide()
        else:
            self.companion.show()
            self.companion.raise_()

    def toggle_chat(self, force_show: bool = False) -> None:
        if self.companion is None:
            return
        if self.chat is None:
            self.chat = ChatWindow(self.profile, self.settings, self.memory, self.companion)
        if self.chat.isVisible() and not force_show:
            self.chat.hide()
            return
        self.position_chat()
        self.chat.show()
        self.chat.raise_()
        self.chat.activateWindow()
        self.chat.compose.setFocus()

    def position_chat(self) -> None:
        if self.chat is None or self.companion is None:
            return
        screen = QApplication.screenAt(self.companion.geometry().center()) or QApplication.primaryScreen()
        if screen is None:
            return
        area = screen.availableGeometry()
        preferred_x = self.companion.x() - self.chat.width() - 16
        if preferred_x < area.left():
            preferred_x = self.companion.x() + self.companion.width() + 16
        preferred_y = self.companion.y() + max(0, self.companion.height() - self.chat.height())
        preferred_x = max(area.left(), min(preferred_x, area.right() - self.chat.width()))
        preferred_y = max(area.top(), min(preferred_y, area.bottom() - self.chat.height()))
        self.chat.move(preferred_x, preferred_y)

    def open_settings(self) -> None:
        self.settings_dialog = SettingsDialog(self)
        self.settings_dialog.exec()

    def apply_settings(self) -> None:
        if self.companion is not None:
            pos = self.companion.pos()
            visible = self.companion.isVisible()
            self.companion.hide()
            self.companion._apply_window_flags()
            self.companion.apply_scale()
            self.companion.move(pos)
            self.companion.base_position = pos
            if visible:
                self.companion.show()
        if self.chat is not None:
            self.chat.model_label.setText(f"Model: {self.settings.get('model', 'llama3.2')}")

    def set_autostart(self, enabled: bool) -> None:
        if enabled:
            AUTOSTART_FILE.parent.mkdir(parents=True, exist_ok=True)
            run_script = ROOT / "run.sh"
            content = textwrap.dedent(
                f"""\
                [Desktop Entry]
                Type=Application
                Name={APP_NAME}
                Comment=Local AI creatures for your Linux desktop
                Exec={run_script}
                Icon={ASSETS / self.profile.icon}
                Terminal=false
                X-GNOME-Autostart-enabled=true
                Categories=Utility;
                """
            )
            AUTOSTART_FILE.write_text(content, encoding="utf-8")
            os.chmod(AUTOSTART_FILE, 0o755)
        else:
            try:
                AUTOSTART_FILE.unlink()
            except FileNotFoundError:
                pass

    def speak(self, text: str) -> None:
        if not bool(self.settings.get("voice", False)):
            return
        command = shutil.which("espeak-ng") or shutil.which("espeak")
        if command is None:
            return
        # Limit speech length so an enormous model response never blocks narration for minutes.
        spoken = " ".join(text.replace("`", "").split())[:900]
        try:
            subprocess.Popen(
                [command, "-s", "165", spoken],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError:
            pass


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setOrganizationName("Scott Pollock")
    app.setQuitOnLastWindowClosed(False)

    font = QFont("Noto Sans", 10)
    app.setFont(font)

    controller = AppController(app)
    app._living_ai_controller = controller  # keep a strong reference for the whole process
    controller.start()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
