@echo off
REM ============================================================
REM  Screen Recorder — Build Executable (uv)
REM  Generates a standalone .exe using PyInstaller
REM ============================================================

cd /d "%~dp0"
SET APP_NAME=ScreenRecorder

echo.
echo  [1/4] Activating virtual environment...
call .venv\Scripts\activate

echo.
echo  Working directory: %CD%

echo.
echo  [2/4] Cleaning old build artifacts...
if exist %APP_NAME%.spec del /f %APP_NAME%.spec
if exist build rmdir /s /q build
if exist dist rmdir /s /q dist

echo.
echo  [3/4] Building executable with PyInstaller...
REM  --collect-all imageio_ffmpeg bundles the static ffmpeg used to mux the
REM  audio track, soundcard ships cffi glue PyInstaller cannot find on its
REM  own, and QtMultimedia drives the microphone.
pyinstaller ^
  --onefile ^
  --windowed ^
  --name "%APP_NAME%" ^
  --collect-all imageio_ffmpeg ^
  --collect-all soundcard ^
  --collect-submodules mss ^
  --hidden-import PyQt6.QtMultimedia ^
  screen_recorder.py

echo.
echo  [4/4] Done!
echo  Your executable is at: %CD%\dist\%APP_NAME%.exe
echo.
pause
