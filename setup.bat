@echo off
REM ============================================================
REM  Screen Recorder — Environment Setup (uv)
REM  Run this once to create venv and install everything
REM ============================================================

cd /d "%~dp0"

echo.
echo  [1/4] Checking uv installation...
where uv >nul 2>&1
IF %ERRORLEVEL% NEQ 0 (
    echo  uv not found. Installing...
    powershell -ExecutionPolicy Bypass -c "irm https://astral.sh/uv/install.ps1 | iex"
    SET "PATH=%USERPROFILE%\.local\bin;%PATH%"
) ELSE (
    echo  uv found.
)

echo.
echo  [2/4] Creating virtual environment with Python 3.11...
uv venv .venv --python 3.11

echo.
echo  [3/4] Installing dependencies...
uv pip install -r requirements.txt

echo.
echo  [4/4] Verifying installation...
.venv\Scripts\python.exe -c "import cv2, numpy, mss, soundcard, imageio_ffmpeg; from PyQt6.QtMultimedia import QAudioSource; print('  All packages installed successfully!')"

echo.
echo  Setup complete! To run the app:
echo    .venv\Scripts\activate
echo    python screen_recorder.py
echo.
echo  Or just double-click run.bat
echo.
pause
