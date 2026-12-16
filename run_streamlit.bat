@echo off
REM TQ2 presentation platform (Streamlit).
REM Double-click this file. It creates .venv on first run, installs requirements, then starts the app.
REM Open the URL printed below in your browser. Press Ctrl+C in this window to stop.
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
  echo [1/3] Creating virtual environment in .venv ...
  py -3 -m venv .venv 2>nul || python -m venv .venv
  if errorlevel 1 (
    echo ERROR: Python 3.9 or newer is required. Install it from python.org and tick "Add to PATH".
    pause
    exit /b 1
  )
)

".venv\Scripts\python.exe" -c "import streamlit, flask, waitress, pandas" >nul 2>&1
if errorlevel 1 (
  echo [2/3] Installing requirements (first run needs internet, about a minute) ...
  ".venv\Scripts\python.exe" -m pip install --upgrade pip >nul
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt
  if errorlevel 1 (
    echo ERROR: installing requirements failed. Check the messages above.
    pause
    exit /b 1
  )
) else (
  echo [2/3] Requirements already installed.
)

echo [3/3] Starting TQ2 presentation platform.
echo.
echo   Local URL:  http://127.0.0.1:8501
echo   Press Ctrl+C to stop.
echo.
".venv\Scripts\python.exe" -m streamlit run streamlit_app.py --server.address 127.0.0.1 --server.port 8501 --browser.gatherUsageStats false
pause
