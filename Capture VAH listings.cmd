@echo off
setlocal
set "PYTHON=%USERPROFILE%\hhc-venv\Scripts\python.exe"

if not exist "%PYTHON%" (
    echo Setting up Python for Hotel Health Checker...
    py -3.12 -m venv "%USERPROFILE%\hhc-venv"
    if errorlevel 1 goto setup_error
)

"%PYTHON%" -c "import bs4, pandas, playwright.sync_api, requests" >nul 2>&1
if errorlevel 1 (
    echo Installing the Hotel Health Checker dependencies...
    "%PYTHON%" -m pip install -r "%~dp0requirements.txt"
    if errorlevel 1 goto setup_error
)

if /I "%~1"=="--dashboard" (
    "%PYTHON%" "%~dp0local_dashboard.py"
) else (
    "%PYTHON%" "%~dp0capture_vah.py" %*
)
set "RESULT=%ERRORLEVEL%"
echo.
pause
exit /b %RESULT%

:setup_error
echo.
echo Setup did not finish. Check the error above for details.
pause
exit /b 1
