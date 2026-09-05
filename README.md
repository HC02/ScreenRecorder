# Screen Recorder

A lightweight screen recorder for Windows built with PyQt6.
Frameless dark UI, microphone and system-sound capture, region selection, and a
window that never shows up in its own recording.

---

## Features

**Capture**

- **Primary display, all displays, or a drawn region** — crosshair overlay with
  a live size read-out
- **15 / 24 / 30 / 60 fps**, with frame pacing tied to the wall clock so the
  file's duration always matches real time
- Saves as `.mp4`

**Sound**

- **Microphone** via Qt's own `QAudioSource` — pick any input device
- **System sound** (whatever the speakers are playing) via WASAPI loopback
- Either one, or both mixed into a single track
- Live level meters, so you can see the audio is actually arriving
- Video and audio are muxed into one `.mp4` at stop, with each track aligned
  against the first video frame — measured drift is well under one frame

**Staying out of frame**

- **Keep this app out of the recording** — the window stays fully visible on
  your screen but the capture never sees it, using the Windows
  display-affinity API (`WDA_EXCLUDEFROMCAPTURE`). On a Windows build that
  does not support it the app minimises itself instead and says so.
- **Shrink to a mini bar** — a small floating timer with meters and a stop
  button, also excluded from the recording

**Interface**

- Frameless window with rounded corners, drag anywhere, custom controls
- Animated 3D heart — idle breathing when stopped, lub-dub while recording
- Auto-timestamped filenames or your own, and a custom output folder

---

## Requirements

- Windows 10 version 2004 or newer (older builds work, but cannot hide the
  window from the capture)
- Python 3.10+

---

## Setup

```bat
setup.bat
```

Creates a virtual environment and installs everything from `requirements.txt`.

---

## Run

```bat
run.bat
```

---

## Build (standalone `.exe`)

```bat
build.bat
```

Output is placed in `dist/`. The bundled ffmpeg adds roughly 25 MB.

---

## Dependencies

| Package | Purpose |
|---|---|
| PyQt6 | UI framework, and microphone capture via QtMultimedia |
| mss | Fast screen capture |
| pyautogui | Screen-capture fallback |
| opencv-python | Video encoding |
| numpy | Frame and sample handling |
| Pillow | Screenshot support for the fallback path |
| soundcard | System-sound (WASAPI loopback) capture |
| imageio-ffmpeg | Bundled ffmpeg binary, used to mux audio into the MP4 |

Every audio and capture backend degrades gracefully: if `soundcard` is missing
the system-sound switch is disabled with an explanation, and if no ffmpeg can
be found the video and audio are saved side by side as `.mp4` and `.wav`
instead of failing.

---

## Notes

- Microphone capture goes through Qt. System sound does not, because Qt exposes
  no loopback API on Windows — that one path uses `soundcard`'s WASAPI support.
- Region sizes are rounded down to even numbers, since MP4 encoders reject odd
  frame dimensions.
- Recording never appears to drop frames: if capture falls behind the requested
  rate, the previous frame is repeated so playback speed and audio sync stay
  correct.

---

## Roadmap

Planned features and their implementation notes live in [ROADMAP.md](ROADMAP.md):
speech-to-subtitle, a floating circular camera view, and scheduled recording
(start delay plus fixed duration).

---

## License

[MIT](LICENSE)
