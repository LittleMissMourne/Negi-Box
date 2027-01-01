@echo off
cd /d "%~dp0"
where pyw >nul 2>nul && (start "" pyw -3 negibox.py & exit /b)
where pythonw >nul 2>nul && (start "" pythonw negibox.py & exit /b)
echo Python is not installed. Get it from https://www.python.org/downloads/
pause
