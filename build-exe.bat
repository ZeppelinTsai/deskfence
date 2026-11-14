@echo off
cd /d "%~dp0"
where py >nul 2>nul && (set PY=py) || (set PY=python)
%PY% -m pip install --quiet --disable-pip-version-check pyinstaller
if not exist deskfence.ico %PY% make_icon.py
%PY% -m PyInstaller --onefile --noconsole --name DeskFence --icon deskfence.ico --add-data "deskfence.ico;." deskfence.py
echo.
echo Done: dist\DeskFence.exe
pause
