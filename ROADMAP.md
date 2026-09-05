# Roadmap

Planned features, with implementation notes against the current codebase.
Nothing here is scheduled — this is a design backlog, kept so the reasoning
behind each idea is not lost between sessions.

---

## 1. Speech to subtitle

**Goal** — Produce a subtitle track from the narration in a recording, so a
walkthrough is searchable and accessible without a manual transcription pass.

**Why it fits now** — `MicRecorder` already writes the microphone to its own
`mic.wav` in the working directory *before* `Finalizer` mixes the sources. That
separation is exactly what a recogniser wants: a clean speech-only track, with
no system audio, music, or notification sounds bleeding into it. Transcribing
the mixed output would be measurably worse.

**Proposed approach**

- Transcribe `mic.wav` after capture stops, on the `Finalizer` thread, before
  the temporary directory is removed. The UI already has a "Finalising…" state
  that this work can report into.
- Prefer a local recogniser (`faster-whisper`, or a `whisper.cpp` binary
  invoked like the bundled ffmpeg) over a network service. Recordings are
  screen contents and voice; uploading them by default would be the wrong
  posture for a local capture tool.
- Write `<name>.srt` beside the `.mp4`, and additionally offer to mux it as a
  soft `mov_text` track. `build_mux_command` already assembles a filter graph,
  so this is one more input plus `-c:s mov_text`.
- Model size should be a user choice: a small model runs on CPU in roughly
  real time, a large one does not.

**Open questions**

- Where does the model live in a `--onefile` build? Whisper weights are
  hundreds of megabytes; the executable is already 135 MB. Downloading the
  model on first use, into the user's cache directory, is likely better than
  bundling it.
- Language selection versus auto-detection, and whether to expose it in the UI
  or infer it once per session.
- Long recordings need progress reporting and a cancel path — transcription is
  not instant the way the current mux is.

**Prerequisite** — This feature is only as good as the microphone track, so it
should not be offered when the microphone source is off.

---

## 2. Floating circular camera view

**Goal** — A round, always-on-top webcam bubble that appears *in* the
recording, for presenter-style walkthroughs.

**Why it is interesting here** — It is the deliberate inverse of the existing
privacy behaviour. The main window and the mini bar call
`exclude_from_capture(widget, True)` so the capture never sees them; the camera
bubble must specifically *not* do that. Both behaviours run in the same app at
the same time, so the distinction has to be explicit in the code rather than
incidental.

**Proposed approach**

- Build on QtMultimedia, which is already a dependency for the microphone:
  `QMediaCaptureSession` + `QCamera` + `QVideoSink`, with frames painted into a
  frameless, translucent, always-on-top `QWidget`.
- Clip to a circle with a `QPainterPath` in `paintEvent` (the same technique
  `HeartWidget` and `ShadowFrame` already use) rather than a mask bitmap, so
  the edge stays antialiased at any size.
- Draggable and resizable, position remembered between sessions. Snap to
  screen corners.

**Two implementation routes, and the trade-off**

1. *Let the compositor do it.* The bubble is a real window, so the existing
   screen-capture path records it for free. Trivial to build; the cost is that
   the bubble's frame rate is tied to the capture rate, and it cannot be
   repositioned or removed after the fact.
2. *Composite in `VideoWorker`.* Draw the camera frame into each captured
   frame in the capture loop. More code and a second frame source to
   synchronise, but it decouples the on-screen preview from what is recorded,
   survives the bubble being dragged, and would later allow recording the
   camera as a separate track for editing.

Route 1 is the right first version. Route 2 is worth revisiting only if
separate-track output is ever wanted.

**Open questions**

- Camera device selection needs the same treatment the audio devices got: a
  picker, a graceful path when no camera is present, and a clear error when
  another application holds the device.
- Mirroring. Users expect their own preview mirrored, but recorded output
  usually should not be. These are two different transforms on the same frame.

---

## 3. Scheduled recording — start delay and fixed duration

**Goal** — Two related controls: a countdown before capture begins, and an
optional automatic stop after a set length.

**Why it fits now** — `_start_recording` already defers the actual capture by
160 ms so the compositor can apply the capture exclusion before frame one. The
countdown is that same deferral, made longer and visible. The auto-stop is a
single `QTimer` calling the existing `_stop_recording`.

**Proposed approach**

- A "Start after" control in the Capture card, alongside frame rate: off / 3 s
  / 5 s / 10 s.
- During the countdown, show the remaining seconds in the hero timer and turn
  the record button into a cancel action. The existing quick-cancel path
  already handles being stopped before capture begins — it tears down the
  working directory and returns to idle — so cancelling a countdown reuses
  proven code rather than adding a new state.
- A "Stop after" control for a fixed length: off / 30 s / 1 min / 5 min /
  custom. Arm the timer in `_on_video_started`, not in `_start_recording`, so
  the requested length measures actual recorded time rather than including
  device setup.
- The countdown must be drawn by a window that is itself excluded from the
  capture, or shown before capture starts. Otherwise the first seconds of every
  recording contain a countdown nobody asked for.

**Open questions**

- Should a scheduled stop be interruptible without discarding the take? It
  should: stopping early must produce a valid file, which the current stop path
  already guarantees.
- A visible countdown overlay on screen is useful for the person being
  recorded, but is a distraction for a solo capture. Likely a separate toggle
  rather than always-on.

---

## Notes on sequencing

Items 1 and 3 are self-contained and touch code that already has the right
shape. Item 2 introduces a second live media source into the capture loop and
is the one most likely to disturb the frame pacing that currently keeps audio
and video in sync — it deserves the same measured verification the audio
alignment received.
