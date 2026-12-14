@echo off
cd /d "%~dp0"
if exist "src-tauri\target\release\bluesnap.exe" (
    start "" "src-tauri\target\release\bluesnap.exe" %*
) else if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" -m bluesnap %*
) else (
    start "" pythonw -m bluesnap %*
)
