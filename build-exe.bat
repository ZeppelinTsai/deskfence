@echo off
cd /d "%~dp0"
where py >nul 2>nul && (set PY=py) || (set PY=python)
%PY% -m pip install --quiet --disable-pip-version-check pyinstaller
%PY% -m PyInstaller --onefile --noconsole --name DeskFence deskfence.py
echo.
echo Done: dist\DeskFence.exe
pause
