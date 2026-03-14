# Screen Recorder

A lightweight, frameless screen recorder for Windows built with PyQt6.
Clean dark UI, animated heartbeat indicator, region capture, and one-click MP4 export.

---

## Features

- **Full screen or custom region** capture — draw any area with a crosshair overlay
- **Animated 3D heart** — idle breathing when stopped, lub-dub heartbeat while recording
- **Frameless window** — custom close & minimise controls, drag anywhere
- **Auto-timestamped filenames** or custom name
- **Custom output folder**
- Saves as `.mp4` (H.264 via OpenCV)

---

## Requirements

- Windows 10 / 11
- Python 3.10+

---

## Setup

```bat
setup.bat
```

This creates a virtual environment and installs all dependencies from `requirements.txt`.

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

Output is placed in `dist/`.

---

## Dependencies

| Package | Purpose |
|---|---|
| PyQt6 | UI framework |
| opencv-python | Video encoding |
| pyautogui | Screen capture |
| numpy | Frame conversion |
| Pillow | Screenshot support |

---

## License

[MIT](LICENSE)
