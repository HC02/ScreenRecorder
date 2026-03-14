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
pyinstaller ^
  --onefile ^
  --windowed ^
  --name "%APP_NAME%" ^
  screen_recorder.py

echo.
echo  [4/4] Done!
echo  Your executable is at: %CD%\dist\%APP_NAME%.exe
echo.
pause
