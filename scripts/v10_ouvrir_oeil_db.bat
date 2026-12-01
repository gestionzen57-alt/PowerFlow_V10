@echo off
setlocal
set "PYTHONUTF8=1"
python "%~dp0v10_visual_lens.py" --open %*
if errorlevel 1 (
    pause
    exit /b 1
)
