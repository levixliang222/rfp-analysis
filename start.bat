@echo off
echo ============================================
echo   RFP Quote Comparison - Starting Services
echo ============================================
echo.

:: Load .env
for /f "usebackq tokens=1,* delims==" %%A in (".env") do (
    if not "%%A"=="" if not "%%A:~0,1%"=="#" set "%%A=%%B"
)

:: Check API key
if "%ANTHROPIC_API_KEY%"=="" (
    echo [ERROR] ANTHROPIC_API_KEY is not set in .env
    echo Please edit .env and add your key, then re-run.
    pause & exit /b 1
)

echo Starting FastAPI backend on http://localhost:8000 ...
start "FastAPI" cmd /k "cd /d "%~dp0" && uvicorn api:app --reload --port 8000"

echo Starting React frontend on http://localhost:5174 ...
start "Frontend" cmd /k "cd /d "%~dp0frontend" && npm run dev -- --port 5174"

echo.
echo Both services are starting. Open http://localhost:5174 in your browser.
pause
