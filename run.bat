@echo off
REM ============================================================
REM  Screen Recorder — Run App
REM ============================================================

cd /d "%~dp0"

call .venv\Scripts\activate
python screen_recorder.py
