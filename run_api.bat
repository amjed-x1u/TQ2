@echo off
REM TQ2 Flask API only (optional). Same engine as the Streamlit platform.
REM Uses the same .venv as run_streamlit.bat. Local address only; debug mode is off.
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Run run_streamlit.bat once first to create the environment.
  pause
  exit /b 1
)
echo API: http://127.0.0.1:5000/api/health  (press Ctrl+C to stop)
".venv\Scripts\waitress-serve.exe" --host=127.0.0.1 --port=5000 app:app
pause
