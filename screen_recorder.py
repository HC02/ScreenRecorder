"""
Screen Recorder — PyQt6

Records the screen (full, all displays, or a drawn region) to MP4, optionally
with microphone and/or system audio, and keeps its own window out of the
recording via the Windows display-affinity API.
"""

import ctypes
import math
import os
import shutil
import subprocess
import sys
import threading
import time
import wave
from ctypes import wintypes
from datetime import datetime

os.environ["QT_LOGGING_RULES"] = "qt.qpa.window=false"

import cv2
import numpy as np

from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QLabel, QLineEdit, QFileDialog, QFrame, QComboBox,
    QSizePolicy,
)
from PyQt6.QtCore import (
    Qt, QTimer, QRect, QRectF, QPoint, QPointF, pyqtSignal, QObject,
    QPropertyAnimation, QEasingCurve, pyqtProperty,
)
from PyQt6.QtGui import (
    QColor, QPalette, QFont, QFontDatabase, QPainter, QPen, QCursor,
    QRadialGradient, QLinearGradient, QPainterPath, QBrush, QFontMetrics,
    QGuiApplication,
)
from PyQt6.QtMultimedia import QAudio, QMediaDevices, QAudioSource, QAudioFormat


# ─── OPTIONAL BACKENDS ────────────────────────────────────────
# Each of these degrades gracefully: the matching UI control is disabled
# with an explanatory tooltip when the import fails.

try:
    import mss
    HAS_MSS = True
except Exception:
    HAS_MSS = False

try:
    import pyautogui
    HAS_PYAUTOGUI = True
except Exception:
    HAS_PYAUTOGUI = False

try:
    import soundcard
    HAS_LOOPBACK = True
except Exception:
    soundcard = None
    HAS_LOOPBACK = False


def find_ffmpeg() -> str:
    """Bundled ffmpeg first, then whatever is on PATH."""
    try:
        import imageio_ffmpeg
        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and os.path.exists(exe):
            return exe
    except Exception:
        pass
    return shutil.which("ffmpeg") or ""


FFMPEG = find_ffmpeg()
HAS_FFMPEG = bool(FFMPEG)

CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


# ─── WINDOWS: KEEP THIS WINDOW OUT OF THE CAPTURE ─────────────

WDA_NONE = 0x00000000
WDA_EXCLUDEFROMCAPTURE = 0x00000011

_user32 = None
if sys.platform == "win32":
    try:
        _user32 = ctypes.windll.user32
        _user32.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
        _user32.SetWindowDisplayAffinity.restype = wintypes.BOOL
    except Exception:
        _user32 = None


def exclude_from_capture(widget, exclude: bool) -> bool:
    """
    Ask the compositor to omit this window from screen captures.

    Needs Windows 10 2004+. The window stays fully visible to the user —
    only capture APIs (ours included) stop seeing it. Returns False when the
    platform refuses, so the caller can fall back to minimising.
    """
    if _user32 is None:
        return False
    try:
        hwnd = int(widget.winId())
    except Exception:
        return False
    affinity = WDA_EXCLUDEFROMCAPTURE if exclude else WDA_NONE
    return bool(_user32.SetWindowDisplayAffinity(hwnd, affinity))


# ─── THEME ────────────────────────────────────────────────────

BG_BASE     = "#0b0d13"   # window body
BG_SURFACE  = "#12151f"   # cards
BG_SUNKEN   = "#0d1018"   # inputs, tracks
BG_HOVER    = "#1a1e2b"
BORDER      = "#232838"
BORDER_SOFT = "#1a1e2c"

ACCENT      = "#6c8bff"
ACCENT_2    = "#9a7bff"
ACCENT_DEEP = "#5673e8"
REC         = "#ff4d5e"
REC_DEEP    = "#e0303f"
OK          = "#3ddc97"
WARN        = "#f5c46b"

TEXT        = "#e9ecf5"
TEXT_DIM    = "#98a1b6"
TEXT_MUTE   = "#5b6478"

FONT_UI   = "'Segoe UI Variable Display', 'Segoe UI', sans-serif"
FONT_MONO = "'Cascadia Mono', Consolas, 'Courier New', monospace"

RADIUS_CARD = 14
RADIUS_WIN  = 16
SHADOW_PAD  = 18          # room around the window for the painted shadow


STYLE = f"""
/* No blanket font rule here: a font-size on QWidget would override every
   QFont set in code (Qt resolves stylesheet fonts last). The base font is
   installed with QApplication.setFont() instead. */
QWidget {{
    color: {TEXT};
}}

QLabel#wordmark {{
    color: {TEXT};
}}
QLabel#section {{
    color: {TEXT_MUTE};
}}
QLabel#rowlabel {{
    font-size: 13px;
    color: {TEXT_DIM};
}}
QLabel#rowlabel_strong {{
    font-size: 13px;
    font-weight: 600;
    color: {TEXT};
}}
QLabel#rowhint {{
    font-size: 11px;
    color: {TEXT_MUTE};
}}
QLabel#status {{
    font-size: 12px;
    font-weight: 600;
    color: {TEXT_DIM};
}}
QLabel#meta {{
    font-family: {FONT_MONO};
    font-size: 11px;
    color: {TEXT_MUTE};
}}
QLabel#footer {{
    font-size: 11px;
    color: {TEXT_MUTE};
}}

QFrame#card {{
    background: {BG_SURFACE};
    border: 1px solid {BORDER_SOFT};
    border-radius: {RADIUS_CARD}px;
}}
QFrame#hero {{
    background: {BG_SURFACE};
    border: 1px solid {BORDER};
    border-radius: {RADIUS_CARD}px;
}}
QFrame#divider {{
    background: {BORDER};
    max-height: 1px;
    min-height: 1px;
    border: none;
}}

QLineEdit {{
    background: {BG_SUNKEN};
    border: 1px solid {BORDER};
    border-radius: 9px;
    padding: 8px 12px;
    font-size: 13px;
    color: {TEXT};
    selection-background-color: {ACCENT};
    selection-color: #0b0d13;
}}
QLineEdit:focus {{
    border: 1px solid {ACCENT};
}}
QLineEdit:read-only {{
    color: {TEXT_DIM};
    background: {BG_SUNKEN};
}}

QComboBox {{
    background: {BG_SUNKEN};
    border: 1px solid {BORDER};
    border-radius: 9px;
    padding: 7px 12px;
    font-size: 12px;
    color: {TEXT_DIM};
}}
QComboBox:hover {{ border-color: {ACCENT_DEEP}; }}
QComboBox:disabled {{ color: {TEXT_MUTE}; border-color: {BORDER_SOFT}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox::down-arrow {{ image: none; }}
QComboBox QAbstractItemView {{
    background: {BG_SURFACE};
    border: 1px solid {BORDER};
    border-radius: 8px;
    padding: 4px;
    outline: none;
    color: {TEXT};
    selection-background-color: {ACCENT_DEEP};
    selection-color: #ffffff;
}}

QPushButton#btn_ghost {{
    background: {BG_SUNKEN};
    border: 1px solid {BORDER};
    border-radius: 9px;
    padding: 8px 14px;
    font-size: 12px;
    font-weight: 600;
    color: {TEXT_DIM};
}}
QPushButton#btn_ghost:hover {{
    border-color: {ACCENT};
    color: {ACCENT};
    background: {BG_HOVER};
}}
QPushButton#btn_ghost:disabled {{
    color: {TEXT_MUTE};
    border-color: {BORDER_SOFT};
}}

QPushButton#btn_record {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                                stop:0 {ACCENT}, stop:1 {ACCENT_2});
    border: none;
    border-radius: 13px;
    padding: 15px 24px;
    font-size: 14px;
    font-weight: 700;
    color: #0b0d13;
}}
QPushButton#btn_record:hover {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                                stop:0 #7f9bff, stop:1 #ab8fff);
}}
QPushButton#btn_record:disabled {{
    background: {BG_HOVER};
    color: {TEXT_MUTE};
}}

QPushButton#btn_stop {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                                stop:0 {REC_DEEP}, stop:1 {REC});
    border: none;
    border-radius: 13px;
    padding: 15px 24px;
    font-size: 14px;
    font-weight: 700;
    color: #ffffff;
}}
QPushButton#btn_stop:hover {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                                stop:0 #ef4152, stop:1 #ff6473);
}}
QPushButton#btn_stop:disabled {{
    background: {BG_HOVER};
    color: {TEXT_MUTE};
}}

QPushButton#btn_wc {{
    background: transparent;
    border: none;
    border-radius: 7px;
    min-width: 30px; max-width: 30px;
    min-height: 30px; max-height: 30px;
}}
QPushButton#btn_wc:hover {{ background: rgba(255,255,255,0.07); }}

QPushButton#btn_mini_stop {{
    background: {REC};
    border: none;
    border-radius: 9px;
    padding: 7px 16px;
    font-size: 12px;
    font-weight: 700;
    color: #ffffff;
}}
QPushButton#btn_mini_stop:hover {{ background: #ff6473; }}

QToolTip {{
    background: {BG_SURFACE};
    color: {TEXT};
    border: 1px solid {BORDER};
    border-radius: 6px;
    padding: 6px 9px;
    font-size: 12px;
}}
"""


UI_STACK   = ("Segoe UI Variable Display", "Segoe UI", "Inter", "Arial")
MONO_STACK = ("Cascadia Mono", "Consolas", "Courier New")


def _first_installed(candidates):
    available = set(QFontDatabase.families())
    for name in candidates:
        if name in available:
            return name
    return candidates[-1]


def tracked_font(size: int, weight: QFont.Weight, spacing: float = 0.0,
                 mono: bool = False) -> QFont:
    """QSS supports no letter-spacing, so tracked type is built here instead."""
    font = QFont(_first_installed(MONO_STACK if mono else UI_STACK), size)
    font.setWeight(weight)
    if spacing:
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, spacing)
    return font


# ─── VIDEO CAPTURE ────────────────────────────────────────────

AREA_SCREEN = "screen"      # primary display
AREA_ALL    = "all"         # every display, stitched
AREA_REGION = "region"      # user-drawn rectangle


class _Grabber:
    """Thin wrapper so the capture loop does not care which backend is used."""

    def __init__(self, area, region):
        self._area = area
        self._region = region
        self._sct = None
        self._box = None

        if HAS_MSS:
            self._sct = mss.MSS() if hasattr(mss, "MSS") else mss.mss()
            mons = self._sct.monitors
            if area == AREA_REGION and region:
                x, y, w, h = region
                self._box = {"left": x, "top": y, "width": w, "height": h}
            elif area == AREA_ALL:
                self._box = dict(mons[0])
            else:
                self._box = dict(mons[1] if len(mons) > 1 else mons[0])
        elif HAS_PYAUTOGUI:
            if area == AREA_REGION and region:
                self._box = tuple(region)
            else:
                size = pyautogui.size()
                self._box = (0, 0, size.width, size.height)
        else:
            raise RuntimeError("No screen-capture backend available "
                               "(install 'mss' or 'pyautogui').")

    @property
    def size(self):
        """Capture size, forced even — most MP4 encoders reject odd dimensions."""
        if self._sct is not None:
            w, h = self._box["width"], self._box["height"]
        else:
            w, h = self._box[2], self._box[3]
        return w - (w % 2), h - (h % 2)

    def grab(self, w, h):
        if self._sct is not None:
            raw = self._sct.grab(self._box)
            # mss hands back BGRA; OpenCV wants BGR, so the alpha channel is
            # simply dropped — no colour conversion pass needed.
            frame = np.asarray(raw, dtype=np.uint8)[:h, :w, :3]
        else:
            shot = pyautogui.screenshot(region=self._box)
            frame = cv2.cvtColor(np.array(shot), cv2.COLOR_RGB2BGR)[:h, :w]
        return np.ascontiguousarray(frame)

    def close(self):
        if self._sct is not None:
            try:
                self._sct.close()
            except Exception:
                pass


class VideoWorker(QObject):
    """Captures frames on a worker thread and writes them with OpenCV."""

    started  = pyqtSignal(int, int)      # width, height
    tick     = pyqtSignal(int, float)    # elapsed seconds, achieved capture fps
    finished = pyqtSignal(int, float)    # frames written, wall-clock duration
    error    = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self._running = False
        self._thread = None
        self.output_path = ""
        self.fps = 24
        self.area = AREA_SCREEN
        self.region = None
        self.start_time = None      # perf_counter() of the first frame

    def configure(self, output_path, fps, area, region):
        self.output_path = output_path
        self.fps = fps
        self.area = area
        self.region = region

    def start(self):
        self._running = True
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        self._running = False

    def join(self, timeout=5.0):
        if self._thread is not None:
            self._thread.join(timeout=timeout)

    def _run(self):
        grabber = None
        writer = None
        try:
            grabber = _Grabber(self.area, self.region)
            w, h = grabber.size
            if w < 2 or h < 2:
                raise RuntimeError("Capture area is too small.")

            writer = cv2.VideoWriter(self.output_path,
                                     cv2.VideoWriter_fourcc(*"mp4v"),
                                     float(self.fps), (w, h))
            if not writer.isOpened():
                raise RuntimeError("Could not open the video file for writing.")

            self.started.emit(w, h)

            interval = 1.0 / self.fps
            max_catch_up = self.fps           # never write more than 1s of dupes at once
            t_start = time.perf_counter()
            self.start_time = t_start
            written = 0
            grabbed = 0
            last_tick = t_start

            while self._running:
                t0 = time.perf_counter()
                frame = grabber.grab(w, h)
                grabbed += 1

                # Frames are written against the wall clock rather than the loop
                # rate: if capture falls behind, the last frame is repeated so the
                # file's duration still matches real time and stays in sync with
                # the audio track.
                due = int((t0 - t_start) / interval) + 1
                due = min(due, written + max_catch_up)
                while written < due:
                    writer.write(frame)
                    written += 1

                now = time.perf_counter()
                if now - last_tick >= 0.25:
                    self.tick.emit(int(now - t_start), grabbed / max(now - t_start, 1e-6))
                    last_tick = now

                sleep = interval - (time.perf_counter() - t0)
                if sleep > 0:
                    time.sleep(sleep)

            duration = time.perf_counter() - t_start
            writer.release()
            writer = None
            grabber.close()
            grabber = None
            self.finished.emit(written, duration)

        except Exception as exc:
            try:
                if writer is not None:
                    writer.release()
                if grabber is not None:
                    grabber.close()
            except Exception:
                pass
            try:
                self.error.emit(str(exc))
            except RuntimeError:
                pass          # application already tearing down


# ─── AUDIO CAPTURE ────────────────────────────────────────────

def _pcm_to_int16(raw: bytes, sample_format) -> np.ndarray:
    """Normalise whatever Qt hands us into signed 16-bit samples."""
    SF = QAudioFormat.SampleFormat
    if sample_format == SF.Float:
        data = np.frombuffer(raw[:len(raw) - len(raw) % 4], dtype="<f4")
        return (np.clip(data, -1.0, 1.0) * 32767.0).astype(np.int16)
    if sample_format == SF.Int32:
        data = np.frombuffer(raw[:len(raw) - len(raw) % 4], dtype="<i4")
        return (data // 65536).astype(np.int16)
    if sample_format == SF.UInt8:
        data = np.frombuffer(raw, dtype=np.uint8).astype(np.int16)
        return ((data - 128) * 256).astype(np.int16)
    return np.frombuffer(raw[:len(raw) - len(raw) % 2], dtype="<i2")


def _rms(samples: np.ndarray) -> float:
    if samples.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(np.square(samples.astype(np.float32) / 32768.0))))


class MicRecorder:
    """
    Microphone capture through Qt's QAudioSource.

    Pull mode on purpose: handing QAudioSource a Python QIODevice to push into
    crashes the interpreter, so the buffer is drained from a timer on the GUI
    thread instead. The source is given half a second of slack so a busy frame
    does not cost samples.
    """

    POLL_MS = 25
    BUFFER_SECONDS = 0.5

    def __init__(self):
        self.path = ""
        self.level = 0.0
        self.error_text = ""
        self._source = None
        self._io = None
        self._wave = None
        self._pump = None
        self._format = None
        self.start_time = None      # perf_counter() of the first sample

    @staticmethod
    def devices():
        return QMediaDevices.audioInputs()

    def start(self, path, device=None) -> bool:
        device = device or QMediaDevices.defaultAudioInput()
        if device is None or device.isNull():
            self.error_text = "No microphone found."
            return False
        try:
            preferred = device.preferredFormat()
            rate = preferred.sampleRate() or 48000
            channels = min(max(preferred.channelCount(), 1), 2)

            audio_format = QAudioFormat()
            audio_format.setSampleRate(rate)
            audio_format.setChannelCount(channels)
            audio_format.setSampleFormat(QAudioFormat.SampleFormat.Int16)

            self._source = QAudioSource(device, audio_format)
            self._source.setBufferSize(
                int(rate * channels * 2 * self.BUFFER_SECONDS))
            self._format = self._source.format()

            self._wave = wave.open(path, "wb")
            self._wave.setnchannels(max(self._format.channelCount(), 1))
            self._wave.setsampwidth(2)
            self._wave.setframerate(self._format.sampleRate() or rate)

            self._io = self._source.start()
            self.start_time = time.perf_counter()
            if self._io is None or self._source.error() != QAudio.Error.NoError:
                raise RuntimeError(self._source.error().name)

            self._pump = QTimer()
            self._pump.timeout.connect(self._drain)
            self._pump.start(self.POLL_MS)

            self.path = path
            return True
        except Exception as exc:
            self.error_text = str(exc)
            self._cleanup()
            return False

    def _drain(self):
        if self._io is None:
            return
        payload = bytes(self._io.readAll())
        if not payload:
            return
        samples = _pcm_to_int16(payload, self._format.sampleFormat())
        self.level = _rms(samples)
        if self._wave is not None:
            self._wave.writeframes(samples.tobytes())

    def stop(self):
        if self._pump is not None:
            self._pump.stop()
        self._drain()                       # keep whatever is still buffered
        try:
            if self._source is not None:
                self._source.stop()
        except Exception:
            pass
        self._cleanup()
        self.level = 0.0

    def _cleanup(self):
        if self._pump is not None:
            self._pump.stop()
            self._pump = None
        if self._wave is not None:
            try:
                self._wave.close()
            except Exception:
                pass
            self._wave = None
        self._io = None
        self._source = None


class LoopbackRecorder:
    """
    System-audio capture (what the speakers are playing).

    Qt exposes no loopback API on Windows, so this one path uses the
    `soundcard` package's WASAPI loopback support.
    """

    SAMPLE_RATE = 48000
    CHANNELS = 2

    def __init__(self):
        self.path = ""
        self.level = 0.0
        self.error_text = ""
        self.start_time = None      # perf_counter() of the first sample
        self._running = False
        self._thread = None

    @staticmethod
    def devices():
        if not HAS_LOOPBACK:
            return []
        try:
            return list(soundcard.all_speakers())
        except Exception:
            return []

    @staticmethod
    def default_device():
        if not HAS_LOOPBACK:
            return None
        try:
            return soundcard.default_speaker()
        except Exception:
            return None

    def start(self, path, speaker_name=None) -> bool:
        if not HAS_LOOPBACK:
            self.error_text = "System audio needs the 'soundcard' package."
            return False
        if speaker_name is None:
            speaker = self.default_device()
            if speaker is None:
                self.error_text = "No playback device found."
                return False
            speaker_name = speaker.name

        self.path = path
        self.error_text = ""
        self.start_time = None
        self._running = True
        self._thread = threading.Thread(target=self._run, args=(path, speaker_name),
                                        daemon=True)
        self._thread.start()
        return True

    def _run(self, path, speaker_name):
        handle = None
        try:
            mic = soundcard.get_microphone(str(speaker_name), include_loopback=True)
            handle = wave.open(path, "wb")
            handle.setnchannels(self.CHANNELS)
            handle.setsampwidth(2)
            handle.setframerate(self.SAMPLE_RATE)

            chunk = self.SAMPLE_RATE // 10          # 100 ms
            with mic.recorder(samplerate=self.SAMPLE_RATE,
                              channels=self.CHANNELS, blocksize=1024) as rec:
                self.start_time = time.perf_counter()
                while self._running:
                    block = rec.record(numframes=chunk)
                    samples = (np.clip(block, -1.0, 1.0) * 32767.0).astype(np.int16)
                    self.level = _rms(samples)
                    handle.writeframes(samples.tobytes())
        except Exception as exc:
            self.error_text = str(exc)
        finally:
            self.level = 0.0
            if handle is not None:
                try:
                    handle.close()
                except Exception:
                    pass

    def stop(self):
        self._running = False

    def join(self, timeout=4.0):
        if self._thread is not None:
            self._thread.join(timeout=timeout)
            self._thread = None


# ─── MUXING ───────────────────────────────────────────────────

def _align_filter(offset: float) -> str:
    """
    Line one audio track up with frame zero of the video.

    `offset` is how long after the first video frame this track's first sample
    was captured — normally negative, because the audio devices are opened
    before the video writer finishes starting up.
    """
    if offset > 0.001:
        return f"adelay={int(round(offset * 1000))}:all=1"
    if offset < -0.001:
        return f"atrim=start={-offset:.3f},asetpts=PTS-STARTPTS"
    return "anull"


def build_mux_command(video_path, audio_tracks, out_path):
    """`audio_tracks` is a list of (wav path, offset in seconds)."""
    cmd = [FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-i", video_path]
    for path, _ in audio_tracks:
        cmd += ["-i", path]

    if len(audio_tracks) == 1:
        chains = [f"[1:a]{_align_filter(audio_tracks[0][1])}[aout]"]
    else:
        chains = [f"[{i + 1}:a]{_align_filter(offset)}[a{i}]"
                  for i, (_, offset) in enumerate(audio_tracks)]
        labels = "".join(f"[a{i}]" for i in range(len(audio_tracks)))
        # normalize=0 keeps each source at its own level instead of halving both.
        chains.append(f"{labels}amix=inputs={len(audio_tracks)}:"
                      f"duration=longest:normalize=0[aout]")

    cmd += ["-filter_complex", ";".join(chains),
            "-map", "0:v:0", "-map", "[aout]",
            "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", out_path]
    return cmd


class Finalizer(QObject):
    """Waits for the audio writers to close, then muxes everything into one MP4."""

    done   = pyqtSignal(str)      # final path
    failed = pyqtSignal(str, str)  # message, fallback path that was kept

    def __init__(self):
        super().__init__()
        self._thread = None

    def run(self, video_path, audio_tracks, out_path, loopback, workdir):
        self._thread = threading.Thread(
            target=self._work,
            args=(video_path, audio_tracks, out_path, loopback, workdir),
            daemon=True,
        )
        self._thread.start()

    def _work(self, video_path, audio_tracks, out_path, loopback, workdir):
        try:
            if loopback is not None:
                loopback.join()

            if not os.path.exists(video_path) or os.path.getsize(video_path) < 2048:
                shutil.rmtree(workdir, ignore_errors=True)
                self.failed.emit("the take was too short to save", "")
                return

            usable = [(p, offset) for p, offset in audio_tracks
                      if os.path.exists(p) and os.path.getsize(p) > 44]

            if not usable:
                shutil.move(video_path, out_path)
                shutil.rmtree(workdir, ignore_errors=True)
                self.done.emit(out_path)
                return

            if not HAS_FFMPEG:
                self._keep_separate(video_path, usable, out_path, workdir,
                                    "ffmpeg was not found")
                return

            result = subprocess.run(build_mux_command(video_path, usable, out_path),
                                    capture_output=True, text=True,
                                    creationflags=CREATE_NO_WINDOW)
            if result.returncode != 0 or not os.path.exists(out_path):
                detail = (result.stderr or "").strip().splitlines()
                self._keep_separate(video_path, usable, out_path, workdir,
                                    detail[-1] if detail else "ffmpeg failed")
                return

            shutil.rmtree(workdir, ignore_errors=True)
            self.done.emit(out_path)

        except Exception as exc:
            try:
                self.failed.emit(str(exc), "")
            except RuntimeError:
                pass

    def _keep_separate(self, video_path, audio_tracks, out_path, workdir, reason):
        """Muxing is unavailable — salvage the takes next to the target file."""
        base, _ = os.path.splitext(out_path)
        try:
            shutil.move(video_path, out_path)
            for index, (path, _offset) in enumerate(audio_tracks):
                suffix = "" if len(audio_tracks) == 1 else f"_{index + 1}"
                shutil.move(path, f"{base}{suffix}.wav")
            shutil.rmtree(workdir, ignore_errors=True)
        except Exception:
            pass
        self.failed.emit(reason, out_path)


# ─── ICONS ────────────────────────────────────────────────────

def paint_icon(painter: QPainter, kind: str, rect: QRectF, color: QColor,
               width: float = 1.6):
    """Small line icons drawn in code so the app needs no asset files."""
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(color, width, Qt.PenStyle.SolidLine,
               Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)

    x, y, w, h = rect.x(), rect.y(), rect.width(), rect.height()
    cx, cy = x + w / 2, y + h / 2

    if kind == "mic":
        capsule = QRectF(cx - w * 0.17, y + h * 0.08, w * 0.34, h * 0.46)
        painter.drawRoundedRect(capsule, w * 0.17, w * 0.17)
        arc = QRectF(cx - w * 0.3, y + h * 0.28, w * 0.6, h * 0.48)
        painter.drawArc(arc, 180 * 16, 180 * 16)
        painter.drawLine(QPointF(cx, y + h * 0.76), QPointF(cx, y + h * 0.92))

    elif kind == "speaker":
        body = QPainterPath()
        body.moveTo(x + w * 0.12, cy - h * 0.16)
        body.lineTo(x + w * 0.30, cy - h * 0.16)
        body.lineTo(x + w * 0.50, cy - h * 0.36)
        body.lineTo(x + w * 0.50, cy + h * 0.36)
        body.lineTo(x + w * 0.30, cy + h * 0.16)
        body.lineTo(x + w * 0.12, cy + h * 0.16)
        body.closeSubpath()
        painter.drawPath(body)
        for radius in (0.16, 0.30):
            arc = QRectF(cx - w * radius, cy - h * radius,
                         w * radius * 2, h * radius * 2)
            arc.translate(w * 0.22, 0)
            painter.drawArc(arc, -55 * 16, 110 * 16)

    elif kind == "monitor":
        painter.drawRoundedRect(QRectF(x + w * 0.08, y + h * 0.16,
                                       w * 0.84, h * 0.54), 3, 3)
        painter.drawLine(QPointF(cx, y + h * 0.70), QPointF(cx, y + h * 0.84))
        painter.drawLine(QPointF(x + w * 0.30, y + h * 0.86),
                         QPointF(x + w * 0.70, y + h * 0.86))

    elif kind == "crop":
        painter.drawLine(QPointF(x + w * 0.28, y + h * 0.06),
                         QPointF(x + w * 0.28, y + h * 0.72))
        painter.drawLine(QPointF(x + w * 0.06, y + h * 0.28),
                         QPointF(x + w * 0.72, y + h * 0.28))
        painter.drawLine(QPointF(x + w * 0.72, y + h * 0.28),
                         QPointF(x + w * 0.72, y + h * 0.94))
        painter.drawLine(QPointF(x + w * 0.28, y + h * 0.72),
                         QPointF(x + w * 0.94, y + h * 0.72))

    elif kind == "folder":
        path = QPainterPath()
        path.moveTo(x + w * 0.10, y + h * 0.78)
        path.lineTo(x + w * 0.10, y + h * 0.24)
        path.lineTo(x + w * 0.42, y + h * 0.24)
        path.lineTo(x + w * 0.52, y + h * 0.36)
        path.lineTo(x + w * 0.90, y + h * 0.36)
        path.lineTo(x + w * 0.90, y + h * 0.78)
        path.closeSubpath()
        painter.drawPath(path)

    elif kind == "shield":
        path = QPainterPath()
        path.moveTo(cx, y + h * 0.10)
        path.lineTo(x + w * 0.84, y + h * 0.26)
        path.lineTo(x + w * 0.84, y + h * 0.54)
        path.cubicTo(x + w * 0.84, y + h * 0.78, cx, y + h * 0.92, cx, y + h * 0.92)
        path.cubicTo(cx, y + h * 0.92, x + w * 0.16, y + h * 0.78,
                     x + w * 0.16, y + h * 0.54)
        path.lineTo(x + w * 0.16, y + h * 0.26)
        path.closeSubpath()
        painter.drawPath(path)

    elif kind == "expand":
        painter.drawLine(QPointF(x + w * 0.18, y + h * 0.46),
                         QPointF(x + w * 0.18, y + h * 0.18))
        painter.drawLine(QPointF(x + w * 0.18, y + h * 0.18),
                         QPointF(x + w * 0.46, y + h * 0.18))
        painter.drawLine(QPointF(x + w * 0.82, y + h * 0.54),
                         QPointF(x + w * 0.82, y + h * 0.82))
        painter.drawLine(QPointF(x + w * 0.82, y + h * 0.82),
                         QPointF(x + w * 0.54, y + h * 0.82))

    painter.restore()


class Combo(QComboBox):
    """QComboBox whose drop-down arrow is drawn rather than loaded as an image."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(30)
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = QColor(TEXT_DIM if self.isEnabled() else TEXT_MUTE)
        painter.setPen(QPen(color, 1.4, Qt.PenStyle.SolidLine,
                            Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        cx, cy = self.width() - 15.0, self.height() / 2
        painter.drawLine(QPointF(cx - 4, cy - 2), QPointF(cx, cy + 2))
        painter.drawLine(QPointF(cx, cy + 2), QPointF(cx + 4, cy - 2))
        painter.end()


class IconWidget(QWidget):
    def __init__(self, kind, size=18, color=TEXT_DIM, parent=None):
        super().__init__(parent)
        self._kind = kind
        self._color = QColor(color)
        self.setFixedSize(size, size)

    def set_color(self, color):
        self._color = QColor(color)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        paint_icon(painter, self._kind,
                   QRectF(0, 0, self.width(), self.height()), self._color)
        painter.end()


def mix(c1: QColor, c2: QColor, t: float) -> QColor:
    t = max(0.0, min(1.0, t))
    return QColor(
        int(c1.red()   + (c2.red()   - c1.red())   * t),
        int(c1.green() + (c2.green() - c1.green()) * t),
        int(c1.blue()  + (c2.blue()  - c1.blue())  * t),
    )


# ─── CONTROLS ─────────────────────────────────────────────────

class ToggleSwitch(QWidget):
    """Animated on/off switch."""

    toggled = pyqtSignal(bool)

    def __init__(self, checked=False, parent=None):
        super().__init__(parent)
        self.setFixedSize(40, 22)
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self._checked = checked
        self._knob = 1.0 if checked else 0.0
        self._hover = False
        self._anim = QPropertyAnimation(self, b"knob", self)
        self._anim.setDuration(170)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)

    def _get_knob(self):
        return self._knob

    def _set_knob(self, value):
        self._knob = value
        self.update()

    knob = pyqtProperty(float, _get_knob, _set_knob)

    def isChecked(self):
        return self._checked

    def setChecked(self, checked, animate=True):
        checked = bool(checked)
        if checked == self._checked:
            return
        self._checked = checked
        target = 1.0 if checked else 0.0
        if animate:
            self._anim.stop()
            self._anim.setStartValue(self._knob)
            self._anim.setEndValue(target)
            self._anim.start()
        else:
            self._set_knob(target)
        self.toggled.emit(checked)

    def enterEvent(self, event):
        self._hover = True
        self.update()

    def leaveEvent(self, event):
        self._hover = False
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.isEnabled():
            self.setChecked(not self._checked)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        h = self.height()
        track = QRectF(0, 0, self.width(), h)
        t = self._knob

        if self.isEnabled():
            off = QColor(BORDER)
            on_a, on_b = QColor(ACCENT), QColor(ACCENT_2)
        else:
            # Dimmed, but still clearly on or off — the whole panel is disabled
            # while a take is running and the user still needs to read it.
            off = QColor(BORDER_SOFT)
            on_a, on_b = QColor(ACCENT).darker(185), QColor(ACCENT_2).darker(185)

        grad = QLinearGradient(0, 0, self.width(), 0)
        grad.setColorAt(0.0, mix(off, on_a, t))
        grad.setColorAt(1.0, mix(off, on_b, t))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(grad))
        painter.drawRoundedRect(track, h / 2, h / 2)

        if self._hover and self.isEnabled():
            painter.setPen(QPen(QColor(255, 255, 255, 40), 1))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(track.adjusted(0.5, 0.5, -0.5, -0.5),
                                    h / 2, h / 2)

        pad = 3.0
        diameter = h - pad * 2
        knob_x = pad + t * (self.width() - diameter - pad * 2)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#f2f4fb" if self.isEnabled() else "#8d96ab"))
        painter.drawEllipse(QRectF(knob_x, pad, diameter, diameter))
        painter.end()


class SegmentedControl(QWidget):
    """Pill selector with a sliding indicator."""

    changed = pyqtSignal(int)

    def __init__(self, options, index=0, parent=None):
        super().__init__(parent)
        self._options = list(options)
        self._index = index
        self._hover = -1
        self._pos = float(index)
        self.setFixedHeight(32)
        self.setMouseTracking(True)
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._anim = QPropertyAnimation(self, b"slide", self)
        self._anim.setDuration(190)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)

    def _get_slide(self):
        return self._pos

    def _set_slide(self, value):
        self._pos = value
        self.update()

    slide = pyqtProperty(float, _get_slide, _set_slide)

    def currentIndex(self):
        return self._index

    def setCurrentIndex(self, index, animate=True, notify=True):
        index = max(0, min(len(self._options) - 1, index))
        if index == self._index:
            return
        self._index = index
        if animate:
            self._anim.stop()
            self._anim.setStartValue(self._pos)
            self._anim.setEndValue(float(index))
            self._anim.start()
        else:
            self._set_slide(float(index))
        if notify:
            self.changed.emit(index)

    def _seg_width(self):
        return (self.width() - 6) / max(len(self._options), 1)

    def _index_at(self, x):
        return max(0, min(len(self._options) - 1, int((x - 3) // self._seg_width())))

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.isEnabled():
            self.setCurrentIndex(self._index_at(event.position().x()))

    def mouseMoveEvent(self, event):
        hover = self._index_at(event.position().x())
        if hover != self._hover:
            self._hover = hover
            self.update()

    def leaveEvent(self, event):
        self._hover = -1
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        painter.setPen(QPen(QColor(BORDER), 1))
        painter.setBrush(QColor(BG_SUNKEN))
        painter.drawRoundedRect(QRectF(0.5, 0.5, self.width() - 1,
                                       self.height() - 1), 10, 10)

        seg = self._seg_width()
        indicator = QRectF(3 + self._pos * seg, 3, seg, self.height() - 6)
        enabled = self.isEnabled()
        grad = QLinearGradient(indicator.left(), 0, indicator.right(), 0)
        grad.setColorAt(0.0, QColor(ACCENT) if enabled else QColor(ACCENT).darker(185))
        grad.setColorAt(1.0, QColor(ACCENT_2) if enabled else QColor(ACCENT_2).darker(185))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(grad))
        painter.drawRoundedRect(indicator, 8, 8)

        painter.setFont(tracked_font(9, QFont.Weight.DemiBold, 0.3))
        for i, text in enumerate(self._options):
            box = QRectF(3 + i * seg, 3, seg, self.height() - 6)
            if not enabled:
                color = QColor(TEXT_DIM if abs(self._pos - i) < 0.5 else TEXT_MUTE)
            elif abs(self._pos - i) < 0.5:
                color = QColor("#0b0d13")
            elif i == self._hover:
                color = QColor(TEXT)
            else:
                color = QColor(TEXT_DIM)
            painter.setPen(color)
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
        painter.end()


class LevelMeter(QWidget):
    """Slim VU bar with a decaying peak marker."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(6)
        self.setMinimumWidth(56)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._value = 0.0
        self._peak = 0.0
        self._active = False

    def set_active(self, active):
        self._active = active
        if not active:
            self._value = 0.0
            self._peak = 0.0
        self.update()

    def set_level(self, level):
        # RMS alone barely moves the bar at speech volume, so shape it.
        shaped = min(1.0, max(0.0, level) ** 0.5 * 1.9)
        self._value = max(shaped, self._value * 0.72)
        self._peak = max(shaped, self._peak * 0.94)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        radius = self.height() / 2

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(BG_SUNKEN))
        painter.drawRoundedRect(QRectF(0, 0, self.width(), self.height()),
                                radius, radius)

        if self._active and self._value > 0.01:
            width = max(self._value * self.width(), self.height())
            grad = QLinearGradient(0, 0, self.width(), 0)
            grad.setColorAt(0.0, QColor(OK))
            grad.setColorAt(0.65, QColor(ACCENT))
            grad.setColorAt(1.0, QColor(REC))
            painter.setBrush(QBrush(grad))
            painter.drawRoundedRect(QRectF(0, 0, width, self.height()),
                                    radius, radius)

            if self._peak > 0.02:
                peak_x = min(self._peak * self.width(), self.width() - 2)
                painter.setBrush(QColor(255, 255, 255, 150))
                painter.drawRoundedRect(QRectF(peak_x - 2, 0, 2, self.height()), 1, 1)
        painter.end()


class ActionButton(QPushButton):
    """Full-bleed record / stop button that paints its own glyph."""

    IDLE, RECORDING, BUSY = "idle", "recording", "busy"

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(52)
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self._mode = self.IDLE
        self._text = "Start Recording"
        self._hover = False

    def set_mode(self, mode, text):
        self._mode = mode
        self._text = text
        self.setCursor(QCursor(
            Qt.CursorShape.ArrowCursor if mode == self.BUSY
            else Qt.CursorShape.PointingHandCursor))
        self.update()

    def enterEvent(self, event):
        self._hover = True
        self.update()

    def leaveEvent(self, event):
        self._hover = False
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        body = QRectF(0, 0, self.width(), self.height())
        grad = QLinearGradient(0, 0, self.width(), 0)
        if not self.isEnabled() or self._mode == self.BUSY:
            grad.setColorAt(0.0, QColor(BG_HOVER))
            grad.setColorAt(1.0, QColor(BG_HOVER))
            fg = QColor(TEXT_MUTE)
        elif self._mode == self.RECORDING:
            grad.setColorAt(0.0, QColor("#ef4152" if self._hover else REC_DEEP))
            grad.setColorAt(1.0, QColor("#ff6473" if self._hover else REC))
            fg = QColor("#ffffff")
        else:
            grad.setColorAt(0.0, QColor("#7f9bff" if self._hover else ACCENT))
            grad.setColorAt(1.0, QColor("#ab8fff" if self._hover else ACCENT_2))
            fg = QColor("#0b0d13")

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(grad))
        painter.drawRoundedRect(body, 13, 13)

        font = tracked_font(11, QFont.Weight.Bold, 0.3)
        painter.setFont(font)
        text_width = QFontMetrics(font).horizontalAdvance(self._text)

        glyph = 14.0
        gap = 11.0
        total = glyph + gap + text_width
        left = (self.width() - total) / 2
        cy = self.height() / 2

        painter.setBrush(fg)
        if self._mode == self.RECORDING:
            painter.drawRoundedRect(
                QRectF(left, cy - glyph / 2, glyph, glyph), 3, 3)
        elif self._mode == self.BUSY:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(fg, 2))
            painter.drawArc(QRectF(left, cy - glyph / 2, glyph, glyph),
                            45 * 16, 250 * 16)
        else:
            painter.drawEllipse(QRectF(left, cy - glyph / 2, glyph, glyph))

        painter.setPen(fg)
        painter.drawText(QRectF(left + glyph + gap, 0, text_width + 2, self.height()),
                         Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                         self._text)
        painter.end()


# ─── HEART ────────────────────────────────────────────────────

class HeartWidget(QWidget):
    """3D heart: idle breathing when stopped, lub-dub while recording."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(64, 64)
        self._scale = 1.0
        self._elapsed = 0.0
        self._recording = False

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(16)                        # ~60 fps

    def set_recording(self, recording: bool):
        self._recording = recording
        self._elapsed = 0.0

    def _tick(self):
        self._elapsed += 0.016
        if self._recording:
            # Two-stage beat at ~70 BPM (0.857 s per cycle).
            t = self._elapsed % 0.857
            if t < 0.10:
                self._scale = 1.00 + 0.22 * (t / 0.10)
            elif t < 0.18:
                self._scale = 1.22 - 0.30 * ((t - 0.10) / 0.08)
            elif t < 0.26:
                self._scale = 0.92 + 0.14 * ((t - 0.18) / 0.08)
            elif t < 0.38:
                self._scale = 1.06 - 0.06 * ((t - 0.26) / 0.12)
            else:
                self._scale = 1.0
        else:
            self._scale = 1.0 + 0.05 * math.sin(self._elapsed * 1.4)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor(BG_SURFACE))

        cx, cy = self.width() / 2, self.height() / 2
        s = min(self.width(), self.height()) * 0.38 * self._scale

        # Soft halo behind the body, brighter while recording. The radius is
        # tied to the widget so the gradient reaches zero before it is clipped.
        reach = min(self.width(), self.height()) / 2
        halo = QRadialGradient(cx, cy, reach)
        alpha = 80 if self._recording else 30
        halo.setColorAt(0.0, QColor(255, 77, 94, alpha))
        halo.setColorAt(0.5, QColor(255, 77, 94, alpha // 3))
        halo.setColorAt(1.0, QColor(255, 77, 94, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(halo))
        painter.drawEllipse(QRectF(cx - reach, cy - reach, reach * 2, reach * 2))

        path = self._heart_path(cx, cy, s)

        body = QRadialGradient(cx - s * 0.20, cy - s * 0.30, s * 1.3)
        if self._recording:
            body.setColorAt(0.00, QColor("#ff9aa8"))
            body.setColorAt(0.35, QColor("#f0455a"))
            body.setColorAt(1.00, QColor("#6d0014"))
        else:
            body.setColorAt(0.00, QColor("#a4707d"))
            body.setColorAt(0.35, QColor("#7d2b3a"))
            body.setColorAt(1.00, QColor("#42030f"))
        painter.setBrush(QBrush(body))
        painter.drawPath(path)

        sheen = QRadialGradient(cx - s * 0.20, cy - s * 0.32, s * 0.55)
        sheen.setColorAt(0.0, QColor(255, 255, 255, 120))
        sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
        painter.setBrush(QBrush(sheen))
        painter.drawPath(path)
        painter.end()

    @staticmethod
    def _heart_path(cx, cy, s) -> QPainterPath:
        path = QPainterPath()
        path.moveTo(cx, cy + s * 0.90)
        path.cubicTo(cx - s * 0.20, cy + s * 0.50,
                     cx - s,        cy + s * 0.10,
                     cx - s,        cy - s * 0.20)
        path.cubicTo(cx - s,        cy - s * 0.62,
                     cx - s * 0.48, cy - s * 0.92,
                     cx,            cy - s * 0.40)
        path.cubicTo(cx + s * 0.48, cy - s * 0.92,
                     cx + s,        cy - s * 0.62,
                     cx + s,        cy - s * 0.20)
        path.cubicTo(cx + s,        cy + s * 0.10,
                     cx + s * 0.20, cy + s * 0.50,
                     cx,            cy + s * 0.90)
        path.closeSubpath()
        return path


class StatusDot(QWidget):
    """Pulsing dot: grey when idle, breathing red while recording."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(10, 10)
        self._recording = False
        self._phase = 0.0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)

    def set_recording(self, recording):
        self._recording = recording
        self._phase = 0.0
        if recording:
            self._timer.start(33)
        else:
            self._timer.stop()
        self.update()

    def _tick(self):
        self._phase += 0.033
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        if self._recording:
            glow = 0.5 + 0.5 * math.sin(self._phase * 4.0)
            painter.setBrush(QColor(255, 77, 94, int(50 + 90 * glow)))
            painter.drawEllipse(QRectF(0, 0, 10, 10))
            painter.setBrush(QColor(REC))
            painter.drawEllipse(QRectF(2, 2, 6, 6))
        else:
            painter.setBrush(QColor(TEXT_MUTE))
            painter.drawEllipse(QRectF(2, 2, 6, 6))
        painter.end()


# ─── TITLE BAR ────────────────────────────────────────────────

class _WCButton(QPushButton):
    """Window control that paints its own glyph."""

    CLOSE = "close"
    MINIMISE = "minimise"

    def __init__(self, kind, parent=None):
        super().__init__(parent)
        self.setObjectName("btn_wc")
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self._kind = kind
        self._hover = False

    def enterEvent(self, event):
        self._hover = True
        self.update()

    def leaveEvent(self, event):
        self._hover = False
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        cx, cy = self.width() / 2, self.height() / 2
        r = 4.5
        color = QColor(REC if (self._hover and self._kind == self.CLOSE)
                       else (TEXT if self._hover else TEXT_MUTE))
        painter.setPen(QPen(color, 1.5, Qt.PenStyle.SolidLine,
                            Qt.PenCapStyle.RoundCap))
        if self._kind == self.CLOSE:
            painter.drawLine(QPointF(cx - r, cy - r), QPointF(cx + r, cy + r))
            painter.drawLine(QPointF(cx + r, cy - r), QPointF(cx - r, cy + r))
        else:
            painter.drawLine(QPointF(cx - r, cy), QPointF(cx + r, cy))
        painter.end()


class AppMark(QWidget):
    """Small gradient badge used as the app's logo."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(22, 22)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        grad = QLinearGradient(0, 0, self.width(), self.height())
        grad.setColorAt(0.0, QColor(ACCENT))
        grad.setColorAt(1.0, QColor(ACCENT_2))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(grad))
        painter.drawRoundedRect(QRectF(0, 0, self.width(), self.height()), 7, 7)
        painter.setBrush(QColor("#0b0d13"))
        painter.drawEllipse(QRectF(7, 7, 8, 8))
        painter.end()


class TitleBar(QWidget):
    def __init__(self, window, title="Screen Recorder", compact=False):
        super().__init__(window)
        self.setFixedHeight(44)
        self._window = window
        self._drag_offset = None

        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 0, 10, 0)
        layout.setSpacing(9)

        layout.addWidget(AppMark(self))
        wordmark = QLabel(title, self)
        wordmark.setObjectName("wordmark")
        wordmark.setFont(tracked_font(10, QFont.Weight.DemiBold, 0.6))
        layout.addWidget(wordmark)
        layout.addStretch()

        if not compact:
            minimise = _WCButton(_WCButton.MINIMISE, self)
            minimise.clicked.connect(window.showMinimized)
            layout.addWidget(minimise)

        close = _WCButton(_WCButton.CLOSE, self)
        close.clicked.connect(window.close)
        layout.addWidget(close)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = (event.globalPosition().toPoint()
                                 - self._window.frameGeometry().topLeft())

    def mouseMoveEvent(self, event):
        if self._drag_offset and event.buttons() & Qt.MouseButton.LeftButton:
            self._window.move(event.globalPosition().toPoint() - self._drag_offset)

    def mouseReleaseEvent(self, event):
        self._drag_offset = None


# ─── SHADOWED FRAMELESS SHELL ─────────────────────────────────

class ShadowFrame(QWidget):
    """
    Rounded body with a hand-painted drop shadow.

    A QGraphicsDropShadowEffect would re-render the whole window on every
    animation frame of the heart, so the shadow is drawn directly instead.
    """

    def __init__(self, radius=RADIUS_WIN, pad=SHADOW_PAD, parent=None):
        super().__init__(parent)
        self._radius = radius
        self._pad = pad

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)

        body = QRectF(self._pad, self._pad,
                      self.width() - self._pad * 2,
                      self.height() - self._pad * 2)

        for i in range(self._pad, 0, -1):
            spread = body.adjusted(-i, -i + 2, i, i + 2)
            alpha = int(46 * (1.0 - i / self._pad) ** 2.2)
            if alpha <= 0:
                continue
            painter.setBrush(QColor(0, 0, 0, alpha))
            painter.drawRoundedRect(spread, self._radius + i, self._radius + i)

        painter.setBrush(QColor(BG_BASE))
        painter.drawRoundedRect(body, self._radius, self._radius)

        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(255, 255, 255, 18), 1))
        painter.drawRoundedRect(body.adjusted(0.5, 0.5, -0.5, -0.5),
                                self._radius, self._radius)
        painter.end()


# ─── MINI BAR ─────────────────────────────────────────────────

class MiniBar(QWidget):
    """Compact floating controller shown while recording."""

    stop_requested = pyqtSignal()
    restore_requested = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.WindowStaysOnTopHint |
            Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setStyleSheet(STYLE)
        self._drag_offset = None

        shell = ShadowFrame(radius=14, pad=12, parent=self)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(shell)

        row = QHBoxLayout(shell)
        row.setContentsMargins(12 + 12, 12 + 8, 12 + 10, 12 + 8)
        row.setSpacing(10)

        self.dot = StatusDot(self)
        self.timer_label = QLabel("00:00:00", self)
        self.timer_label.setFont(tracked_font(13, QFont.Weight.Bold, 1.0, mono=True))

        meters = QVBoxLayout()
        meters.setSpacing(3)
        self.mic_meter = LevelMeter(self)
        self.sys_meter = LevelMeter(self)
        for meter in (self.mic_meter, self.sys_meter):
            meter.setFixedWidth(52)
            meters.addWidget(meter)

        self.btn_expand = QPushButton(self)
        self.btn_expand.setObjectName("btn_wc")
        self.btn_expand.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.btn_expand.setToolTip("Show the full window")
        self.btn_expand.clicked.connect(self.restore_requested.emit)
        self.btn_expand.paintEvent = self._paint_expand

        self.btn_stop = QPushButton("Stop", self)
        self.btn_stop.setObjectName("btn_mini_stop")
        self.btn_stop.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.btn_stop.clicked.connect(self.stop_requested.emit)

        row.addWidget(self.dot)
        row.addWidget(self.timer_label)
        row.addLayout(meters)
        row.addWidget(self.btn_expand)
        row.addWidget(self.btn_stop)

        self.setFixedSize(self.sizeHint())

    def _paint_expand(self, event):
        QPushButton.paintEvent(self.btn_expand, event)
        painter = QPainter(self.btn_expand)
        paint_icon(painter, "expand",
                   QRectF(6, 6, self.btn_expand.width() - 12,
                          self.btn_expand.height() - 12),
                   QColor(TEXT_DIM))
        painter.end()

    def set_time(self, text):
        self.timer_label.setText(text)

    def set_meters(self, mic_on, sys_on):
        self.mic_meter.set_active(mic_on)
        self.sys_meter.set_active(sys_on)
        self.mic_meter.setVisible(mic_on)
        self.sys_meter.setVisible(sys_on)
        self.adjustSize()
        self.setFixedSize(self.sizeHint())

    def place_top_right(self):
        screen = QGuiApplication.primaryScreen().availableGeometry()
        self.move(screen.right() - self.width() - 24, screen.top() + 24)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = (event.globalPosition().toPoint()
                                 - self.frameGeometry().topLeft())

    def mouseMoveEvent(self, event):
        if self._drag_offset and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_offset)

    def mouseReleaseEvent(self, event):
        self._drag_offset = None


# ─── REGION SELECTOR ──────────────────────────────────────────

class RegionSelector(QWidget):
    """Full-screen crosshair overlay for drawing a capture rectangle."""

    region_selected = pyqtSignal(tuple)
    cancelled = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.WindowStaysOnTopHint |
            Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setCursor(QCursor(Qt.CursorShape.CrossCursor))

        self._screen = QGuiApplication.primaryScreen()
        self.setGeometry(self._screen.geometry())
        self.showFullScreen()

        self.origin = QPoint()
        self.current = QPoint()
        self.selecting = False
        self._done = False

    def _selection(self) -> QRect:
        return QRect(self.origin, self.current).normalized()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor(6, 8, 13, 150))

        hint_font = tracked_font(11, QFont.Weight.DemiBold, 0.8)
        painter.setFont(hint_font)
        hint = "Drag to choose an area     ·     Esc to cancel"
        metrics = QFontMetrics(hint_font)
        pill = QRectF(0, 0, metrics.horizontalAdvance(hint) + 32, 38)
        pill.moveCenter(QPointF(self.width() / 2, 64))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(18, 21, 31, 235))
        painter.drawRoundedRect(pill, 19, 19)
        painter.setPen(QColor(TEXT))
        painter.drawText(pill, Qt.AlignmentFlag.AlignCenter, hint)

        if not self.selecting:
            painter.end()
            return

        rect = self._selection()

        # Punch the selection out of the dim layer so it previews true colour.
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
        painter.fillRect(rect, Qt.GlobalColor.transparent)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)

        painter.setPen(QPen(QColor(ACCENT), 1.5))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(rect)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(ACCENT))
        for corner in (rect.topLeft(), rect.topRight(),
                       rect.bottomLeft(), rect.bottomRight()):
            painter.drawEllipse(QPointF(corner), 3.5, 3.5)

        ratio = self._screen.devicePixelRatio()
        label = f"{round(rect.width() * ratio)} × {round(rect.height() * ratio)}"
        label_font = tracked_font(10, QFont.Weight.Bold, 0.8, mono=True)
        painter.setFont(label_font)
        metrics = QFontMetrics(label_font)
        badge = QRectF(0, 0, metrics.horizontalAdvance(label) + 18, 24)
        if rect.top() > 34:
            badge.moveTo(rect.left(), rect.top() - 30)
        else:
            badge.moveTo(rect.left(), rect.bottom() + 8)
        painter.setBrush(QColor(ACCENT))
        painter.drawRoundedRect(badge, 7, 7)
        painter.setPen(QColor("#0b0d13"))
        painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, label)
        painter.end()

    def mousePressEvent(self, event):
        self.origin = event.pos()
        self.current = event.pos()
        self.selecting = True
        self.update()

    def mouseMoveEvent(self, event):
        if self.selecting:
            self.current = event.pos()
            self.update()

    def mouseReleaseEvent(self, event):
        self.selecting = False
        rect = QRect(self.origin, event.pos()).normalized()
        self._done = True
        self.close()

        # Qt reports logical pixels; the capture backends want physical ones.
        # Sizes are forced even here rather than silently at capture time, so
        # the number shown to the user is the number that gets encoded.
        ratio = self._screen.devicePixelRatio()
        origin = self._screen.geometry().topLeft()
        width = round(rect.width() * ratio)
        height = round(rect.height() * ratio)
        width -= width % 2
        height -= height % 2

        if width >= 16 and height >= 16:
            self.region_selected.emit((
                round((origin.x() + rect.x()) * ratio),
                round((origin.y() + rect.y()) * ratio),
                width,
                height,
            ))
        else:
            self.cancelled.emit()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self._done = True
            self.close()
            self.cancelled.emit()

    def closeEvent(self, event):
        if not self._done:
            self._done = True
            self.cancelled.emit()
        event.accept()


# ─── MAIN WINDOW ──────────────────────────────────────────────

FPS_CHOICES = (15, 24, 30, 60)
AREA_CHOICES = (AREA_SCREEN, AREA_ALL, AREA_REGION)
CONTENT_WIDTH = 552
TMP_DIRNAME = ".screenrec_tmp"


def section_label(text) -> QLabel:
    label = QLabel(text.upper())
    label.setObjectName("section")
    label.setFont(tracked_font(8, QFont.Weight.Bold, 1.4))
    return label


def make_card() -> tuple:
    card = QFrame()
    card.setObjectName("card")
    layout = QVBoxLayout(card)
    layout.setContentsMargins(16, 10, 16, 10)
    layout.setSpacing(8)
    return card, layout


def divider() -> QFrame:
    line = QFrame()
    line.setObjectName("divider")
    line.setFrameShape(QFrame.Shape.NoFrame)
    return line


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle("Screen Recorder")
        self.setStyleSheet(STYLE)

        self.video = VideoWorker()
        self.video.started.connect(self._on_video_started)
        self.video.tick.connect(self._on_tick)
        self.video.finished.connect(self._on_video_finished)
        self.video.error.connect(self._on_error)

        self.mic = MicRecorder()
        self.loopback = LoopbackRecorder()

        self.finalizer = Finalizer()
        self.finalizer.done.connect(self._on_finalized)
        self.finalizer.failed.connect(self._on_finalize_failed)

        self.region = None
        self.is_recording = False
        self._used_loopback = False
        self._final_path = ""
        self._video_tmp = ""
        self._workdir = ""
        self._hidden_by_affinity = False
        self._selector = None
        self._want_mic = False
        self._want_system = False
        self._used_mic = False
        self._size_cache = {}

        self.mini = MiniBar()
        self.mini.stop_requested.connect(self._stop_recording)
        self.mini.restore_requested.connect(self._restore_from_mini)

        self._build_ui()
        self._refresh_devices()
        self._sync_area_controls()
        self._sync_audio_controls()

        self._meter_timer = QTimer(self)
        self._meter_timer.timeout.connect(self._poll_levels)

        self.adjustSize()
        self.setFixedWidth(CONTENT_WIDTH + SHADOW_PAD * 2)

    # ── construction ─────────────────────────────────────────

    def _build_ui(self):
        shell = ShadowFrame()
        self.setCentralWidget(shell)

        outer = QVBoxLayout(shell)
        outer.setContentsMargins(SHADOW_PAD, SHADOW_PAD, SHADOW_PAD, SHADOW_PAD)
        outer.setSpacing(0)
        outer.addWidget(TitleBar(self))

        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(20, 0, 20, 16)
        layout.setSpacing(7)
        outer.addWidget(body)

        layout.addWidget(self._build_hero())
        layout.addSpacing(4)

        layout.addWidget(section_label("Capture"))
        layout.addWidget(self._build_capture_card())
        layout.addSpacing(1)

        layout.addWidget(section_label("Audio"))
        layout.addWidget(self._build_audio_card())
        layout.addSpacing(1)

        layout.addWidget(section_label("Output"))
        layout.addWidget(self._build_output_card())
        layout.addSpacing(1)

        layout.addWidget(section_label("While recording"))
        layout.addWidget(self._build_privacy_card())
        layout.addSpacing(8)

        self.btn_record = ActionButton()
        self.btn_record.clicked.connect(self._toggle_recording)
        layout.addWidget(self.btn_record)

        self.footer = QLabel(self._initial_footer())
        self.footer.setObjectName("footer")
        self.footer.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.footer.setWordWrap(True)
        self.footer.setMinimumHeight(20)
        layout.addWidget(self.footer)

    def _build_hero(self) -> QFrame:
        hero = QFrame()
        hero.setObjectName("hero")
        row = QHBoxLayout(hero)
        row.setContentsMargins(20, 12, 14, 12)
        row.setSpacing(12)

        left = QVBoxLayout()
        left.setSpacing(3)

        status_row = QHBoxLayout()
        status_row.setSpacing(8)
        self.dot = StatusDot()
        self.status_label = QLabel("Ready")
        self.status_label.setObjectName("status")
        status_row.addWidget(self.dot)
        status_row.addWidget(self.status_label)
        status_row.addStretch()

        self.timer_label = QLabel("00:00:00")
        self.timer_label.setFont(tracked_font(24, QFont.Weight.Bold, 1.0, mono=True))

        self.meta_label = QLabel("—")
        self.meta_label.setObjectName("meta")

        left.addLayout(status_row)
        left.addWidget(self.timer_label)
        left.addWidget(self.meta_label)

        row.addLayout(left)
        row.addStretch()
        self.heart = HeartWidget()
        row.addWidget(self.heart, alignment=Qt.AlignmentFlag.AlignVCenter)
        return hero

    def _build_capture_card(self) -> QFrame:
        card, layout = make_card()

        self.area_control = SegmentedControl(["Screen", "All displays", "Region"], 0)
        self.area_control.changed.connect(self._on_area_changed)
        layout.addLayout(self._labelled_row("monitor", "Area", self.area_control))

        self.region_display = QLineEdit("No area chosen")
        self.region_display.setReadOnly(True)
        self.btn_region = QPushButton("Choose area")
        self.btn_region.setObjectName("btn_ghost")
        self.btn_region.setFixedWidth(112)
        self.btn_region.clicked.connect(self._select_region)

        self.region_row = QWidget()
        region_layout = QHBoxLayout(self.region_row)
        region_layout.setContentsMargins(30, 0, 0, 0)
        region_layout.setSpacing(8)
        region_layout.addWidget(self.region_display)
        region_layout.addWidget(self.btn_region)
        layout.addWidget(self.region_row)

        self.fps_control = SegmentedControl([str(f) for f in FPS_CHOICES], 1)
        self.fps_control.changed.connect(lambda _: self._update_meta())
        layout.addLayout(self._labelled_row("crop", "Frame rate", self.fps_control))
        return card

    def _build_audio_card(self) -> QFrame:
        card, layout = make_card()

        self.mic_toggle = ToggleSwitch(False)
        self.mic_meter = LevelMeter()
        self.mic_meter.setFixedWidth(56)
        self.mic_combo = Combo()
        self.mic_toggle.toggled.connect(lambda _: self._sync_audio_controls())
        layout.addLayout(self._audio_row("mic", "Microphone", self.mic_combo,
                                         self.mic_meter, self.mic_toggle))

        layout.addWidget(divider())

        self.sys_toggle = ToggleSwitch(False)
        self.sys_meter = LevelMeter()
        self.sys_meter.setFixedWidth(56)
        self.sys_combo = Combo()
        self.sys_toggle.toggled.connect(lambda _: self._sync_audio_controls())
        layout.addLayout(self._audio_row("speaker", "System sound", self.sys_combo,
                                         self.sys_meter, self.sys_toggle))
        return card

    def _build_output_card(self) -> QFrame:
        card, layout = make_card()

        self.name_input = QLineEdit()
        self.name_input.setPlaceholderText("Leave blank for a timestamped name")
        layout.addLayout(self._labelled_row("crop", "File name", self.name_input))

        self.folder_input = QLineEdit(
            os.path.join(os.path.expanduser("~"), "Videos"))
        self.folder_input.setReadOnly(True)
        btn_browse = QPushButton("Browse")
        btn_browse.setObjectName("btn_ghost")
        btn_browse.setFixedWidth(84)
        btn_browse.clicked.connect(self._browse_folder)

        folder_row = QHBoxLayout()
        folder_row.setSpacing(8)
        folder_row.addWidget(self.folder_input)
        folder_row.addWidget(btn_browse)
        layout.addLayout(self._labelled_row("folder", "Folder", folder_row))
        return card

    def _build_privacy_card(self) -> QFrame:
        card, layout = make_card()

        self.hide_toggle = ToggleSwitch(True)
        self.hide_toggle.setToolTip(
            "Uses the Windows display-affinity API: the window stays on your "
            "screen but the recording never sees it.")
        layout.addLayout(self._labelled_row(
            "shield", "Keep this app out of the recording", self.hide_toggle,
            hint="Stays visible to you — invisible to the capture"))

        layout.addWidget(divider())

        self.mini_toggle = ToggleSwitch(True)
        self.mini_toggle.setToolTip(
            "Collapses to a small floating timer with a stop button.")
        layout.addLayout(self._labelled_row(
            "expand", "Shrink to a mini bar", self.mini_toggle))
        return card

    # ── row builders ─────────────────────────────────────────

    def _labelled_row(self, icon, text, control, hint=None) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(IconWidget(icon, 18, TEXT_MUTE),
                      alignment=Qt.AlignmentFlag.AlignVCenter)

        column = QVBoxLayout()
        column.setSpacing(1)
        label = QLabel(text)
        label.setObjectName("rowlabel")
        column.addWidget(label)
        if hint:
            note = QLabel(hint)
            note.setObjectName("rowhint")
            column.addWidget(note)
        row.addLayout(column)

        if hint or isinstance(control, ToggleSwitch):
            row.addStretch()
        else:
            label.setFixedWidth(78)

        if isinstance(control, QHBoxLayout):
            row.addLayout(control, 1)
        elif isinstance(control, ToggleSwitch):
            row.addWidget(control, alignment=Qt.AlignmentFlag.AlignVCenter)
        else:
            row.addWidget(control, 1)
        return row

    def _audio_row(self, icon, text, combo, meter, toggle) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(9)
        row.addWidget(IconWidget(icon, 18, TEXT_MUTE),
                      alignment=Qt.AlignmentFlag.AlignVCenter)
        label = QLabel(text)
        label.setObjectName("rowlabel_strong")
        label.setFixedWidth(94)
        row.addWidget(label)
        row.addWidget(combo, 1)
        row.addWidget(meter, alignment=Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(toggle, alignment=Qt.AlignmentFlag.AlignVCenter)
        return row

    def _initial_footer(self) -> str:
        notes = []
        if not HAS_LOOPBACK:
            notes.append("System sound needs the 'soundcard' package")
        if not HAS_FFMPEG:
            notes.append("ffmpeg not found — audio will be saved as a separate .wav")
        return "   ·   ".join(notes)

    # ── device lists ─────────────────────────────────────────

    def _refresh_devices(self):
        self.mic_combo.clear()
        devices = MicRecorder.devices()
        for device in devices:
            self.mic_combo.addItem(device.description(), device)
        if not devices:
            self.mic_combo.addItem("No microphone found")
            self.mic_toggle.setEnabled(False)
            self.mic_toggle.setToolTip("No audio input device is available.")

        self.sys_combo.clear()
        speakers = LoopbackRecorder.devices()
        for speaker in speakers:
            self.sys_combo.addItem(speaker.name, speaker.name)
        default = LoopbackRecorder.default_device()
        if default is not None:
            index = self.sys_combo.findData(default.name)
            if index >= 0:
                self.sys_combo.setCurrentIndex(index)
        if not speakers:
            self.sys_combo.addItem("Not available")
            self.sys_toggle.setEnabled(False)
            self.sys_toggle.setToolTip(
                "System-sound capture needs the 'soundcard' package "
                "(pip install soundcard).")

    def _selected_mic(self):
        data = self.mic_combo.currentData()
        return data if data is not None else QMediaDevices.defaultAudioInput()

    def _selected_speaker(self):
        return self.sys_combo.currentData()

    # ── state sync ───────────────────────────────────────────

    def _sync_area_controls(self):
        is_region = AREA_CHOICES[self.area_control.currentIndex()] == AREA_REGION
        self.region_row.setVisible(is_region)
        self.adjustSize()
        self._update_meta()

    def _sync_audio_controls(self):
        mic_on = self.mic_toggle.isChecked() and self.mic_toggle.isEnabled()
        sys_on = self.sys_toggle.isChecked() and self.sys_toggle.isEnabled()
        self.mic_combo.setEnabled(mic_on)
        self.sys_combo.setEnabled(sys_on)
        self.mic_meter.set_active(self.is_recording and mic_on)
        self.sys_meter.set_active(self.is_recording and sys_on)
        self._update_meta()

    def _capture_size(self, area):
        if area not in self._size_cache:
            try:
                grabber = _Grabber(area, None)
                self._size_cache[area] = grabber.size
                grabber.close()
            except Exception:
                self._size_cache[area] = None
        return self._size_cache[area]

    def _update_meta(self):
        if self.is_recording:
            return
        fps = FPS_CHOICES[self.fps_control.currentIndex()]
        area = AREA_CHOICES[self.area_control.currentIndex()]
        if area == AREA_REGION and self.region:
            size = f"{self.region[2]} × {self.region[3]}"
        elif area == AREA_REGION:
            size = "no area chosen"
        else:
            dimensions = self._capture_size(area)
            size = f"{dimensions[0]} × {dimensions[1]}" if dimensions else "unknown"

        tracks = []
        if self.mic_toggle.isChecked() and self.mic_toggle.isEnabled():
            tracks.append("mic")
        if self.sys_toggle.isChecked() and self.sys_toggle.isEnabled():
            tracks.append("system")
        audio = " + ".join(tracks) if tracks else "no audio"
        self.meta_label.setText(f"{size}  ·  {fps} fps  ·  {audio}")

    # ── actions ──────────────────────────────────────────────

    def _browse_folder(self):
        folder = QFileDialog.getExistingDirectory(
            self, "Choose output folder", self.folder_input.text())
        if folder:
            self.folder_input.setText(folder)

    def _on_area_changed(self, index):
        self._sync_area_controls()
        if AREA_CHOICES[index] == AREA_REGION and self.region is None:
            self._select_region()

    def _select_region(self):
        self.hide()
        # A timer rather than sleep(), so the compositor gets a chance to
        # repaint without freezing the UI thread.
        QTimer.singleShot(180, self._open_selector)

    def _open_selector(self):
        self._selector = RegionSelector()
        self._selector.region_selected.connect(self._on_region_selected)
        self._selector.cancelled.connect(self._on_region_cancelled)

    def _on_region_selected(self, region):
        self.region = region
        self.region_display.setText(
            f"x {region[0]}   y {region[1]}   {region[2]} × {region[3]} px")
        self._show_again()
        self._update_meta()

    def _on_region_cancelled(self):
        if self.region is None:
            self.area_control.setCurrentIndex(0)
            self._sync_area_controls()
        self._show_again()

    def _show_again(self):
        self.show()
        self.raise_()
        self.activateWindow()

    def _restore_from_mini(self):
        self.mini.hide()
        self._show_again()
        if self.is_recording and self.hide_toggle.isChecked():
            exclude_from_capture(self, True)

    def _toggle_recording(self):
        if self.is_recording:
            self._stop_recording()
        else:
            self._start_recording()

    # ── recording ────────────────────────────────────────────

    def _build_output_path(self) -> str:
        name = self.name_input.text().strip()
        if not name:
            name = f"recording_{datetime.now().strftime('%Y-%m-%d_%H-%M-%S')}"
        for bad in '<>:"/\\|?*':
            name = name.replace(bad, "-")
        folder = self.folder_input.text().strip() or os.path.expanduser("~")
        os.makedirs(folder, exist_ok=True)
        return os.path.join(folder, f"{name}.mp4")

    def _start_recording(self):
        area = AREA_CHOICES[self.area_control.currentIndex()]
        if area == AREA_REGION and not self.region:
            self.footer.setText("Choose a capture area first.")
            return

        try:
            self._final_path = self._build_output_path()
            self._workdir = os.path.join(os.path.dirname(self._final_path),
                                         TMP_DIRNAME)
            os.makedirs(self._workdir, exist_ok=True)
            self._video_tmp = os.path.join(self._workdir, "video.mp4")
        except Exception as exc:
            self.footer.setText(f"Cannot write there: {exc}")
            return

        self.is_recording = True
        self._used_mic = False
        self._used_loopback = False
        # Latch the audio choice now: the controls are about to be disabled
        # for the duration of the take, and isEnabled() would then read False.
        self._want_mic = self.mic_toggle.isChecked() and self.mic_toggle.isEnabled()
        self._want_system = self.sys_toggle.isChecked() and self.sys_toggle.isEnabled()
        self.footer.setText("")
        self.btn_record.set_mode(ActionButton.RECORDING, "Stop Recording")
        self.status_label.setText("Starting…")
        self._set_controls_enabled(False)

        self._engage_privacy()
        # Give the compositor a moment to apply the exclusion before the first
        # frame is grabbed, otherwise the window can appear in frame one.
        QTimer.singleShot(160, lambda: self._begin_capture(area))

    def _begin_capture(self, area):
        if not self.is_recording:
            # Stopped again before capture began — no worker will report back,
            # so tidy up and return to idle here.
            shutil.rmtree(self._workdir, ignore_errors=True)
            self._reset_idle()
            self.footer.setText("Recording cancelled.")
            return

        warnings = []

        if self._want_mic:
            path = os.path.join(self._workdir, "mic.wav")
            if self.mic.start(path, self._selected_mic()):
                self._used_mic = True
            else:
                warnings.append(f"Microphone off: {self.mic.error_text}")

        if self._want_system:
            path = os.path.join(self._workdir, "system.wav")
            if self.loopback.start(path, self._selected_speaker()):
                self._used_loopback = True
            else:
                warnings.append(f"System sound off: {self.loopback.error_text}")

        if warnings:
            self.footer.setText("   ·   ".join(warnings))

        fps = FPS_CHOICES[self.fps_control.currentIndex()]
        self.video.configure(self._video_tmp, fps, area, self.region)
        self.video.start()

    def _stop_recording(self):
        if not self.is_recording:
            return
        self.is_recording = False
        self.status_label.setText("Finalising…")
        self.btn_record.set_mode(ActionButton.BUSY, "Finalising…")
        self.btn_record.setEnabled(False)
        self.dot.set_recording(False)
        self.heart.set_recording(False)
        self._meter_timer.stop()
        self.mic_meter.set_active(False)
        self.sys_meter.set_active(False)

        self.video.stop()
        self.mic.stop()
        self.loopback.stop()
        self._release_privacy()

    def _set_controls_enabled(self, enabled):
        for widget in (self.area_control, self.fps_control, self.btn_region,
                       self.name_input, self.folder_input, self.mic_toggle,
                       self.sys_toggle, self.mic_combo, self.sys_combo,
                       self.hide_toggle, self.mini_toggle):
            widget.setEnabled(enabled)
        self.btn_record.setEnabled(True)
        if enabled:
            self._refresh_device_enabled_state()
            self._sync_audio_controls()

    def _refresh_device_enabled_state(self):
        if not MicRecorder.devices():
            self.mic_toggle.setEnabled(False)
        if not LoopbackRecorder.devices():
            self.sys_toggle.setEnabled(False)

    # ── hiding the window from the capture ───────────────────

    def _engage_privacy(self):
        self._hidden_by_affinity = False
        if not self.hide_toggle.isChecked():
            if self.mini_toggle.isChecked():
                self._show_mini()
                self.hide()
            return

        use_mini = self.mini_toggle.isChecked()
        if use_mini:
            self._show_mini()

        ok = exclude_from_capture(self, True)
        if use_mini:
            ok = exclude_from_capture(self.mini, True) and ok

        self._hidden_by_affinity = ok
        if ok:
            if use_mini:
                self.hide()
        else:
            # No display-affinity support: the only way to stay out of frame
            # is to get the windows off the screen entirely.
            self.mini.hide()
            self.showMinimized()
            self.footer.setText(
                "This Windows build cannot exclude a window from capture — "
                "minimised instead.")

    def _release_privacy(self):
        exclude_from_capture(self, False)
        exclude_from_capture(self.mini, False)
        self.mini.hide()
        if self.isMinimized():
            self.showNormal()
        self._show_again()

    def _show_mini(self):
        self.mini.set_meters(self._want_mic, self._want_system)
        self.mini.set_time("00:00:00")
        self.mini.dot.set_recording(True)
        self.mini.show()
        self.mini.place_top_right()
        self.mini.raise_()

    # ── worker callbacks ─────────────────────────────────────

    def _on_video_started(self, width, height):
        self.status_label.setText("Recording")
        self.dot.set_recording(True)
        self.heart.set_recording(True)
        fps = FPS_CHOICES[self.fps_control.currentIndex()]
        tracks = []
        if self._used_mic:
            tracks.append("mic")
        if self._used_loopback:
            tracks.append("system")
        audio = " + ".join(tracks) if tracks else "no audio"
        self.meta_label.setText(f"{width} × {height}  ·  {fps} fps  ·  {audio}")
        self.btn_record.set_mode(ActionButton.RECORDING, "Stop Recording")
        self._meter_timer.start(40)
        self.mic_meter.set_active(self._used_mic)
        self.sys_meter.set_active(self._used_loopback)

    def _on_tick(self, seconds, capture_fps):
        text = f"{seconds // 3600:02d}:{(seconds % 3600) // 60:02d}:{seconds % 60:02d}"
        self.timer_label.setText(text)
        self.mini.set_time(text)

    def _poll_levels(self):
        mic_level = self.mic.level
        sys_level = self.loopback.level
        self.mic_meter.set_level(mic_level)
        self.sys_meter.set_level(sys_level)
        self.mini.mic_meter.set_level(mic_level)
        self.mini.sys_meter.set_level(sys_level)

    def _audio_tracks(self):
        """Pair each recorded track with its offset from the first video frame."""
        base = self.video.start_time
        tracks = []
        for recorder, used in ((self.mic, self._used_mic),
                               (self.loopback, self._used_loopback)):
            if not used or not recorder.path:
                continue
            if base is None or recorder.start_time is None:
                offset = 0.0
            else:
                offset = recorder.start_time - base
            tracks.append((recorder.path, offset))
        return tracks

    def _on_video_finished(self, frames, duration):
        self.finalizer.run(self._video_tmp, self._audio_tracks(),
                           self._final_path,
                           self.loopback if self._used_loopback else None,
                           self._workdir)

    def _on_finalized(self, path):
        self._reset_idle()
        self.footer.setText(f"Saved  →  {path}")

    def _on_finalize_failed(self, reason, path):
        self._reset_idle()
        if path:
            self.footer.setText(
                f"Saved video and audio separately ({reason})  →  {path}")
        else:
            self.footer.setText(f"Could not finish the file: {reason}")

    def _on_error(self, message):
        self.is_recording = False
        self.mic.stop()
        self.loopback.stop()
        self._release_privacy()
        if self._workdir:
            shutil.rmtree(self._workdir, ignore_errors=True)
        self._reset_idle()
        self.footer.setText(f"Recording failed: {message}")

    def _reset_idle(self):
        self.is_recording = False
        self._meter_timer.stop()
        self.dot.set_recording(False)
        self.heart.set_recording(False)
        self.status_label.setText("Ready")
        self.timer_label.setText("00:00:00")
        self.btn_record.setEnabled(True)
        self.btn_record.set_mode(ActionButton.IDLE, "Start Recording")
        self._set_controls_enabled(True)
        self.mic_meter.set_active(False)
        self.sys_meter.set_active(False)
        self._update_meta()

    # ── shutdown ─────────────────────────────────────────────

    def closeEvent(self, event):
        if self.is_recording:
            self.video.stop()
            self.mic.stop()
            self.loopback.stop()
            self.video.join(timeout=4)
            self.loopback.join(timeout=3)
        exclude_from_capture(self, False)
        self.mini.close()
        event.accept()


# ─── ENTRY POINT ──────────────────────────────────────────────

def main():
    if sys.platform == "win32":
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)   # per-monitor v2
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass

    app = QApplication(sys.argv)
    app.setApplicationName("Screen Recorder")
    app.setStyle("Fusion")
    app.setFont(tracked_font(9, QFont.Weight.Normal))

    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor(BG_BASE))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(TEXT))
    palette.setColor(QPalette.ColorRole.Base, QColor(BG_SUNKEN))
    palette.setColor(QPalette.ColorRole.Text, QColor(TEXT))
    palette.setColor(QPalette.ColorRole.Button, QColor(BG_SURFACE))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor(TEXT))
    palette.setColor(QPalette.ColorRole.Highlight, QColor(ACCENT))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor(BG_SURFACE))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor(TEXT))
    app.setPalette(palette)

    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
