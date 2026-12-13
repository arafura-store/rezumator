@echo off
chcp 65001 >nul
title Rezumator video
cd /d "%~dp0"

where py >nul 2>nul
if errorlevel 1 (
  echo Python nu este instalat. Il instalez acum, dureaza 1-2 minute...
  winget install -e --id Python.Python.3.12 --accept-source-agreements --accept-package-agreements
  echo.
  echo Gata. Inchide aceasta fereastra si da din nou dublu-click pe PORNESTE.bat
  pause
  exit /b
)

if not exist ".venv\Scripts\python.exe" (
  echo Prima pornire: pregatesc aplicatia. Dureaza cateva minute, doar o data...
  py -3 -m venv .venv
  ".venv\Scripts\python.exe" -m pip install --upgrade pip
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt
)

echo Actualizez descarcatorul de videoclipuri...
".venv\Scripts\python.exe" -m pip install -q --upgrade yt-dlp

echo.
echo Aplicatia se deschide in browser. NU inchide aceasta fereastra cat o folosesti.
start "" cmd /c "timeout /t 4 >nul & start http://localhost:8501"
".venv\Scripts\python.exe" -m streamlit run app.py --server.headless true --server.port 8501 --browser.gatherUsageStats false
pause
