@echo off
cd /d "%~dp0"
where pyw >nul 2>nul && (start "" pyw deskfence.py) || (start "" pythonw deskfence.py)
