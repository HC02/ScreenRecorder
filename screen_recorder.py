"""
Screen Recorder — PyQt6 UI
Features: Start/Stop, naming, folder selection, region selection
"""

import sys
import os
os.environ["QT_LOGGING_RULES"] = "qt.qpa.window=false"
import cv2
import numpy as np
import pyautogui
import math
import threading
import time
from datetime import datetime

from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QLabel, QLineEdit, QFileDialog, QRubberBand,
    QSizePolicy, QFrame, QProgressBar, QSystemTrayIcon, QMenu
)
from PyQt6.QtCore import (
    Qt, QTimer, QRect, QSize, QPoint, pyqtSignal, QObject, QThread
)
from PyQt6.QtGui import (
    QColor, QPalette, QFont, QIcon, QPainter, QPen, QScreen,
    QPixmap, QCursor, QAction, QRadialGradient, QPainterPath, QBrush
)


# ─── RECORDER ENGINE ──────────────────────────────────────────

class RecorderWorker(QObject):
    started = pyqtSignal()
    stopped = pyqtSignal(str)
    elapsed = pyqtSignal(int)
    error = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self._running = False
        self.fps = 20
        self.region = None
        self.output_path = ""

    def set_params(self, output_path, fps=20, region=None):
        self.output_path = output_path
        self.fps = fps
        self.region = region

    def start_recording(self):
        self._running = True
        self._thread = threading.Thread(target=self._record, daemon=True)
        self._thread.start()

    def stop_recording(self):
        self._running = False

    def _record(self):
        try:
            if self.region:
                w, h = self.region[2], self.region[3]
            else:
                screen = pyautogui.size()
                w, h = screen.width, screen.height

            fourcc = cv2.VideoWriter_fourcc(*"mp4v")
            out = cv2.VideoWriter(self.output_path, fourcc, self.fps, (w, h))

            self.started.emit()
            start_time = time.time()
            interval = 1.0 / self.fps

            while self._running:
                t0 = time.time()
                shot = pyautogui.screenshot(region=self.region)
                frame = cv2.cvtColor(np.array(shot), cv2.COLOR_RGB2BGR)
                out.write(frame)
                self.elapsed.emit(int(time.time() - start_time))
                sleep = interval - (time.time() - t0)
                if sleep > 0:
                    time.sleep(sleep)

            out.release()
            try:
                self.stopped.emit(self.output_path)
            except RuntimeError:
                pass  # app already closing
        except Exception as e:
            try:
                self.error.emit(str(e))
            except RuntimeError:
                pass  # app already closing


# ─── REGION SELECTOR OVERLAY ──────────────────────────────────

class RegionSelector(QWidget):
    region_selected = pyqtSignal(tuple)

    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.WindowStaysOnTopHint |
            Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowOpacity(0.4)
        self.setCursor(QCursor(Qt.CursorShape.CrossCursor))

        screen = QApplication.primaryScreen().geometry()
        self.setGeometry(screen)
        self.showFullScreen()

        self.origin = QPoint()
        self.current = QPoint()
        self.selecting = False

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(0, 0, 0, 100))

        if self.selecting:
            rect = QRect(self.origin, self.current).normalized()
            painter.fillRect(rect, QColor(0, 0, 0, 0))
            painter.setPen(QPen(QColor(99, 179, 237), 2, Qt.PenStyle.SolidLine))
            painter.drawRect(rect)

            # Show dimensions
            w = abs(self.current.x() - self.origin.x())
            h = abs(self.current.y() - self.origin.y())
            label = f"{w} × {h}"
            painter.setPen(QColor(255, 255, 255))
            painter.setFont(QFont("Consolas", 11, QFont.Weight.Bold))
            painter.drawText(rect.x() + 6, rect.y() - 8, label)

    def mousePressEvent(self, event):
        self.origin = event.pos()
        self.current = event.pos()
        self.selecting = True
        self.update()

    def mouseMoveEvent(self, event):
        self.current = event.pos()
        self.update()

    def mouseReleaseEvent(self, event):
        self.selecting = False
        rect = QRect(self.origin, event.pos()).normalized()
        self.close()
        if rect.width() > 10 and rect.height() > 10:
            self.region_selected.emit((rect.x(), rect.y(), rect.width(), rect.height()))

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.close()


# ─── HEART WIDGET ─────────────────────────────────────────────

class HeartWidget(QWidget):
    """3D animated heart with lub-dub heartbeat or idle breathing."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(70, 70)
        self._scale    = 1.0
        self._elapsed  = 0.0
        self._recording = False

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(16)   # ~60 fps

    def set_recording(self, recording: bool):
        self._recording = recording
        self._elapsed   = 0.0

    def _tick(self):
        dt = 0.016
        self._elapsed += dt

        if self._recording:
            # Lub-dub at ~70 BPM  → 0.857 s per beat
            t = self._elapsed % 0.857
            if   t < 0.10:  self._scale = 1.0  + 0.22 * (t / 0.10)          # lub rise
            elif t < 0.18:  self._scale = 1.22 - 0.30 * ((t - 0.10) / 0.08) # lub fall + dip
            elif t < 0.26:  self._scale = 0.92 + 0.14 * ((t - 0.18) / 0.08) # dub rise
            elif t < 0.38:  self._scale = 1.06 - 0.06 * ((t - 0.26) / 0.12) # dub fall
            else:           self._scale = 1.0                                  # rest
        else:
            # Gentle idle breath
            self._scale = 1.0 + 0.05 * math.sin(self._elapsed * 1.4)

        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        w, h = self.width(), self.height()
        cx, cy = w / 2, h / 2

        # Fill widget background to match card
        painter.fillRect(self.rect(), QColor(PANEL_BG))

        s = min(w, h) * 0.40 * self._scale
        path = self._heart_path(cx, cy, s)

        # 3D body gradient: bright pink top-left → deep red bottom-right
        grad = QRadialGradient(cx - s * 0.20, cy - s * 0.30, s * 1.3)
        if self._recording:
            grad.setColorAt(0.0, QColor("#ff8fa3"))
            grad.setColorAt(0.35, QColor("#e84057"))
            grad.setColorAt(1.0,  QColor("#7a0010"))
        else:
            grad.setColorAt(0.0, QColor("#d47080"))
            grad.setColorAt(0.35, QColor("#a0293a"))
            grad.setColorAt(1.0,  QColor("#5a0010"))

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(grad))
        painter.drawPath(path)

        # Specular sheen — small white radial highlight upper-left
        shine = QRadialGradient(cx - s * 0.20, cy - s * 0.30, s * 0.55)
        shine.setColorAt(0.0, QColor(255, 255, 255, 110))
        shine.setColorAt(1.0, QColor(255, 255, 255,   0))
        painter.setBrush(QBrush(shine))
        painter.drawPath(path)

        painter.end()

    @staticmethod
    def _heart_path(cx, cy, s) -> QPainterPath:
        path = QPainterPath()
        path.moveTo(cx, cy + s * 0.90)                                   # bottom tip
        # left curve up
        path.cubicTo(cx - s * 0.20, cy + s * 0.50,
                     cx - s,        cy + s * 0.10,
                     cx - s,        cy - s * 0.20)
        # left top lobe
        path.cubicTo(cx - s,        cy - s * 0.62,
                     cx - s * 0.48, cy - s * 0.92,
                     cx,            cy - s * 0.40)
        # right top lobe
        path.cubicTo(cx + s * 0.48, cy - s * 0.92,
                     cx + s,        cy - s * 0.62,
                     cx + s,        cy - s * 0.20)
        # right curve down
        path.cubicTo(cx + s,        cy + s * 0.10,
                     cx + s * 0.20, cy + s * 0.50,
                     cx,            cy + s * 0.90)
        path.closeSubpath()
        return path


# ─── TITLE BAR ────────────────────────────────────────────────

class _WCButton(QPushButton):
    """Window-control button that paints its own icon."""

    CLOSE    = "close"
    COLLAPSE = "collapse"

    def __init__(self, kind: str, parent=None):
        super().__init__(parent)
        self.setObjectName("btn_wc")
        self._kind = kind

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        cx = self.width()  / 2
        cy = self.height() / 2
        r  = 5.5
        pen = QPen(QColor(TEXT_MUTED), 1.6, Qt.PenStyle.SolidLine,
                   Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)

        if self._kind == self.CLOSE:
            painter.drawLine(int(cx - r), int(cy - r), int(cx + r), int(cy + r))
            painter.drawLine(int(cx + r), int(cy - r), int(cx - r), int(cy + r))
        else:  # collapse / minimise  — horizontal dash
            painter.drawLine(int(cx - r), int(cy), int(cx + r), int(cy))

        painter.end()


class TitleBar(QWidget):
    def __init__(self, parent: QMainWindow):
        super().__init__(parent)
        self.setFixedHeight(40)
        self._win      = parent
        self._drag_pos = None

        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 0, 8, 0)
        layout.setSpacing(4)

        layout.addStretch()

        btn_min = _WCButton(_WCButton.COLLAPSE, self)
        btn_min.clicked.connect(self._win.showMinimized)
        layout.addWidget(btn_min)

        btn_close = _WCButton(_WCButton.CLOSE, self)
        btn_close.clicked.connect(self._win.close)
        layout.addWidget(btn_close)

    # ── drag to move ──────────────────────────────────────────
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self._win.frameGeometry().topLeft()

    def mouseMoveEvent(self, event):
        if self._drag_pos and event.buttons() & Qt.MouseButton.LeftButton:
            self._win.move(event.globalPosition().toPoint() - self._drag_pos)

    def mouseReleaseEvent(self, event):
        self._drag_pos = None


# ─── MAIN WINDOW ──────────────────────────────────────────────

DARK_BG      = "#0f1117"
PANEL_BG     = "#1a1d27"
BORDER       = "#2a2d3e"
ACCENT       = "#63b3ed"
ACCENT_HOVER = "#4da3e9"
RED          = "#fc5c65"
RED_HOVER    = "#eb3b5a"
GREEN        = "#26de81"
TEXT_PRIMARY = "#e8eaf0"
TEXT_MUTED   = "#6b7280"
FONT_MONO    = "Consolas, 'Courier New', monospace"


STYLE = f"""
QMainWindow, QWidget#root {{
    background: {DARK_BG};
}}

QWidget {{
    font-family: 'Segoe UI', sans-serif;
    color: {TEXT_PRIMARY};
}}

QLabel#title {{
    font-size: 22px;
    font-weight: 700;
    letter-spacing: 1px;
    color: {TEXT_PRIMARY};
}}

QLabel#subtitle {{
    font-size: 12px;
    color: {TEXT_MUTED};
    letter-spacing: 2px;
    text-transform: uppercase;
}}

QLabel#section {{
    font-size: 11px;
    font-weight: 600;
    color: {TEXT_MUTED};
    letter-spacing: 1.5px;
}}

QLabel#timer {{
    font-family: {FONT_MONO};
    font-size: 42px;
    font-weight: 700;
    color: {TEXT_PRIMARY};
    letter-spacing: 3px;
}}

QLabel#status {{
    font-size: 12px;
    color: {TEXT_MUTED};
}}

QFrame#card {{
    background: {PANEL_BG};
    border: 1px solid {BORDER};
    border-radius: 12px;
}}

QLineEdit {{
    background: {DARK_BG};
    border: 1px solid {BORDER};
    border-radius: 8px;
    padding: 9px 14px;
    font-size: 13px;
    color: {TEXT_PRIMARY};
    selection-background-color: {ACCENT};
}}

QLineEdit:focus {{
    border: 1px solid {ACCENT};
}}

QLineEdit:read-only {{
    color: {TEXT_MUTED};
}}

QPushButton#btn_primary {{
    background: {ACCENT};
    border: none;
    border-radius: 8px;
    padding: 10px 18px;
    font-size: 13px;
    font-weight: 600;
    color: #0f1117;
}}
QPushButton#btn_primary:hover {{
    background: {ACCENT_HOVER};
}}

QPushButton#btn_ghost {{
    background: transparent;
    border: 1px solid {BORDER};
    border-radius: 8px;
    padding: 10px 18px;
    font-size: 13px;
    color: {TEXT_MUTED};
}}
QPushButton#btn_ghost:hover {{
    border-color: {ACCENT};
    color: {ACCENT};
}}

QPushButton#btn_record {{
    background: {ACCENT};
    border: none;
    border-radius: 10px;
    padding: 14px 32px;
    font-size: 15px;
    font-weight: 700;
    color: #0f1117;
    letter-spacing: 0.5px;
}}
QPushButton#btn_record:hover {{
    background: {ACCENT_HOVER};
}}

QPushButton#btn_stop {{
    background: {RED};
    border: none;
    border-radius: 10px;
    padding: 14px 32px;
    font-size: 15px;
    font-weight: 700;
    color: white;
    letter-spacing: 0.5px;
}}
QPushButton#btn_stop:hover {{
    background: {RED_HOVER};
}}

QPushButton#btn_region {{
    background: transparent;
    border: 1px dashed {BORDER};
    border-radius: 8px;
    padding: 10px 18px;
    font-size: 13px;
    color: {TEXT_MUTED};
}}
QPushButton#btn_region:hover {{
    border-color: {ACCENT};
    color: {ACCENT};
}}

QPushButton#btn_wc {{
    background: transparent;
    border: none;
    border-radius: 6px;
    min-width: 28px;
    max-width: 28px;
    min-height: 28px;
    max-height: 28px;
}}
QPushButton#btn_wc:hover {{
    background: rgba(255,255,255,0.08);
}}

QFrame#dot_idle {{
    background: {TEXT_MUTED};
    border-radius: 5px;
    min-width: 10px;
    max-width: 10px;
    min-height: 10px;
    max-height: 10px;
}}
QFrame#dot_recording {{
    background: {RED};
    border-radius: 5px;
    min-width: 10px;
    max-width: 10px;
    min-height: 10px;
    max-height: 10px;
}}
"""


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle("Screen Recorder")
        self.setMinimumWidth(520)
        self.setMaximumWidth(600)
        self.setStyleSheet(STYLE)

        self.recorder = RecorderWorker()
        self.recorder.started.connect(self._on_started)
        self.recorder.stopped.connect(self._on_stopped)
        self.recorder.elapsed.connect(self._on_elapsed)
        self.recorder.error.connect(self._on_error)

        self.region = None
        self.is_recording = False

        self._build_ui()
        self._blink_timer = QTimer()
        self._blink_timer.timeout.connect(self._blink_dot)
        self._blink_state = True

    def _build_ui(self):
        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # ── Custom title bar ──
        layout.addWidget(TitleBar(self))

        # ── Content area ──
        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(28, 8, 28, 28)
        content_layout.setSpacing(20)
        layout.addWidget(content)
        layout = content_layout   # redirect remaining adds into content

        # ── Header ──
        header = QVBoxLayout()
        header.setSpacing(4)
        title = QLabel("SCREEN RECORDER")
        title.setObjectName("title")
        sub = QLabel("CAPTURE · RECORD · EXPORT")
        sub.setObjectName("subtitle")
        header.addWidget(title)
        header.addWidget(sub)
        layout.addLayout(header)

        # ── Timer card ──
        timer_card = QFrame()
        timer_card.setObjectName("card")
        timer_layout = QVBoxLayout(timer_card)
        timer_layout.setContentsMargins(24, 20, 24, 20)
        timer_layout.setSpacing(8)

        dot_row = QHBoxLayout()
        self.dot = QFrame()
        self.dot.setObjectName("dot_idle")
        self.status_label = QLabel("Ready to record")
        self.status_label.setObjectName("status")
        dot_row.addWidget(self.dot)
        dot_row.addWidget(self.status_label)
        dot_row.addStretch()

        self.timer_label = QLabel("00:00:00")
        self.timer_label.setObjectName("timer")
        self.timer_label.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)

        self.heart = HeartWidget()

        timer_row = QHBoxLayout()
        timer_row.setSpacing(0)
        timer_row.addWidget(self.timer_label)
        timer_row.addStretch()
        timer_row.addWidget(self.heart)

        timer_layout.addLayout(dot_row)
        timer_layout.addLayout(timer_row)
        layout.addWidget(timer_card)

        # ── Settings card ──
        settings_card = QFrame()
        settings_card.setObjectName("card")
        settings_layout = QVBoxLayout(settings_card)
        settings_layout.setContentsMargins(20, 18, 20, 18)
        settings_layout.setSpacing(14)

        # File name
        name_label = QLabel("FILE NAME")
        name_label.setObjectName("section")
        self.name_input = QLineEdit()
        self.name_input.setPlaceholderText("recording_name  (leave blank for timestamp)")

        # Output folder
        folder_label = QLabel("OUTPUT FOLDER")
        folder_label.setObjectName("section")
        folder_row = QHBoxLayout()
        folder_row.setSpacing(8)
        self.folder_input = QLineEdit()
        self.folder_input.setReadOnly(True)
        self.folder_input.setText(os.path.join(os.path.expanduser("~"), "Videos"))
        btn_browse = QPushButton("Browse")
        btn_browse.setObjectName("btn_ghost")
        btn_browse.setFixedWidth(80)
        btn_browse.clicked.connect(self._browse_folder)
        folder_row.addWidget(self.folder_input)
        folder_row.addWidget(btn_browse)

        # Region
        region_label = QLabel("CAPTURE AREA")
        region_label.setObjectName("section")
        region_row = QHBoxLayout()
        region_row.setSpacing(8)
        self.region_display = QLineEdit()
        self.region_display.setReadOnly(True)
        self.region_display.setText("Full Screen")
        btn_select = QPushButton("⊹  Select Region")
        btn_select.setObjectName("btn_region")
        btn_select.setFixedWidth(130)
        btn_select.clicked.connect(self._select_region)
        btn_clear = QPushButton("✕")
        btn_clear.setObjectName("btn_ghost")
        btn_clear.setFixedWidth(36)
        btn_clear.clicked.connect(self._clear_region)
        region_row.addWidget(self.region_display)
        region_row.addWidget(btn_select)
        region_row.addWidget(btn_clear)

        settings_layout.addWidget(name_label)
        settings_layout.addWidget(self.name_input)
        settings_layout.addWidget(folder_label)
        settings_layout.addLayout(folder_row)
        settings_layout.addWidget(region_label)
        settings_layout.addLayout(region_row)
        layout.addWidget(settings_card)

        # ── Record button ──
        self.btn_record = QPushButton("⏺   Start Recording")
        self.btn_record.setObjectName("btn_record")
        self.btn_record.clicked.connect(self._toggle_recording)
        layout.addWidget(self.btn_record)

        # ── Last saved ──
        self.saved_label = QLabel("")
        self.saved_label.setObjectName("status")
        self.saved_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.saved_label.setWordWrap(True)
        layout.addWidget(self.saved_label)

    # ── Actions ──────────────────────────────────────────────

    def _browse_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Select Output Folder",
                                                   self.folder_input.text())
        if folder:
            self.folder_input.setText(folder)

    def _select_region(self):
        self.hide()
        time.sleep(0.3)
        self.selector = RegionSelector()
        self.selector.region_selected.connect(self._on_region_selected)
        self.selector.show()

    def _on_region_selected(self, region):
        self.region = region
        self.region_display.setText(f"x:{region[0]}  y:{region[1]}  {region[2]}×{region[3]} px")
        self.show()

    def _clear_region(self):
        self.region = None
        self.region_display.setText("Full Screen")

    def _toggle_recording(self):
        if not self.is_recording:
            self._start_recording()
        else:
            self._stop_recording()

    def _build_output_path(self):
        name = self.name_input.text().strip()
        if not name:
            name = f"recording_{datetime.now().strftime('%Y-%m-%d_%H-%M-%S')}"
        folder = self.folder_input.text().strip() or os.path.expanduser("~")
        os.makedirs(folder, exist_ok=True)
        return os.path.join(folder, f"{name}.mp4")

    def _start_recording(self):
        path = self._build_output_path()
        self.recorder.set_params(output_path=path, fps=20, region=self.region)
        self.recorder.start_recording()

    def _stop_recording(self):
        self.recorder.stop_recording()

    # ── Recorder signals ─────────────────────────────────────

    def _on_started(self):
        self.is_recording = True
        self.heart.set_recording(True)
        self.btn_record.setText("⏹   Stop Recording")
        self.btn_record.setObjectName("btn_stop")
        self.btn_record.setStyleSheet("")
        self.btn_record.setStyleSheet(STYLE)
        self.dot.setObjectName("dot_recording")
        self.dot.setStyleSheet("")
        self.status_label.setText("Recording...")
        self.saved_label.setText("")
        self._blink_timer.start(600)

    def _on_stopped(self, path):
        self.is_recording = False
        self.heart.set_recording(False)
        self._blink_timer.stop()
        self.dot.setObjectName("dot_idle")
        self.dot.setStyleSheet("")
        self.status_label.setText("Ready to record")
        self.btn_record.setText("⏺   Start Recording")
        self.btn_record.setObjectName("btn_record")
        self.btn_record.setStyleSheet("")
        self.btn_record.setStyleSheet(STYLE)
        self.saved_label.setText(f"✓  Saved → {path}")

    def _on_elapsed(self, seconds):
        h = seconds // 3600
        m = (seconds % 3600) // 60
        s = seconds % 60
        self.timer_label.setText(f"{h:02d}:{m:02d}:{s:02d}")

    def _on_error(self, msg):
        self.status_label.setText(f"Error: {msg}")
        self._on_stopped("")

    def _blink_dot(self):
        self._blink_state = not self._blink_state
        color = RED if self._blink_state else "#4a1a1a"
        self.dot.setStyleSheet(f"background: {color}; border-radius: 5px;")

    def closeEvent(self, event):
        if self.is_recording:
            self.recorder.stop_recording()
            if hasattr(self.recorder, '_thread'):
                self.recorder._thread.join(timeout=3)
        event.accept()


# ─── ENTRY POINT ──────────────────────────────────────────────

if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setApplicationName("Screen Recorder")
    app.setStyle("Fusion")

    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor(15, 17, 23))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(232, 234, 240))
    app.setPalette(palette)

    window = MainWindow()
    window.show()
    sys.exit(app.exec())
