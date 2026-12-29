@echo off
setlocal
cd /d "%~dp0"

echo Starting MarketMind...
echo.

if not exist "frontend\node_modules\" (
  echo Installing frontend dependencies...
  pushd frontend
  call npm install
  if errorlevel 1 (
    echo Frontend install failed.
    pause
    exit /b 1
  )
  popd
)

if not exist "backend\.venv\Scripts\python.exe" (
  echo Creating backend virtual environment...
  python -m venv "backend\.venv"
  if errorlevel 1 (
    echo Failed to create the backend virtual environment.
    pause
    exit /b 1
  )
)

"backend\.venv\Scripts\python.exe" -c "import fastapi, uvicorn" >nul 2>&1
if errorlevel 1 (
  echo Installing backend dependencies...
  "backend\.venv\Scripts\python.exe" -m pip install -r "backend\requirements.txt"
  if errorlevel 1 (
    echo Backend install failed.
    pause
    exit /b 1
  )
)

start "MarketMind Backend" /D "%~dp0backend" cmd /k ".venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8080 --reload --timeout-graceful-shutdown 2"
start "MarketMind Frontend" /D "%~dp0frontend" cmd /k "npm run dev"

echo Backend:  http://127.0.0.1:8080
echo Frontend: http://localhost:3000
echo.
echo Close the Backend and Frontend windows to stop the services.
endlocal
