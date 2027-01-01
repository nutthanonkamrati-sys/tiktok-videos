@echo off
rem One-time setup: installs the Kaggle tool and checks the render notebook every 4 hours (restarts it if it stopped).
if not exist "%USERPROFILE%\.kaggle\kaggle.json" (echo Put kaggle.json in %USERPROFILE%\.kaggle first, then run this again. & pause & exit /b)
py -3 --version >nul 2>nul || (echo Installing Python, please wait... & winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements)
py -3 --version >nul 2>nul || (echo Python is installed now: CLOSE this window, open a NEW cmd window and paste the same line again. & pause & exit /b)
py -3 -m pip install --user --upgrade kaggle
if not exist "%USERPROFILE%\Documents\autorender" mkdir "%USERPROFILE%\Documents\autorender"
curl -s -o "%USERPROFILE%\Documents\autorender\kaggle_restart.py" https://raw.githubusercontent.com/nutthanonkamrati-sys/tiktok-videos/main/tools/kaggle_restart.py
for /f "delims=" %%p in ('py -3 -c "import sys;print(sys.executable)"') do set "PY=%%p"
schtasks /create /tn "Kaggle render restart" /tr "\"%PY%\" \"%USERPROFILE%\Documents\autorender\kaggle_restart.py\"" /sc hourly /mo 4 /f
"%PY%" "%USERPROFILE%\Documents\autorender\kaggle_restart.py"
echo.
echo Done. Last lines of the log:
powershell -command "Get-Content $env:USERPROFILE\Documents\autorender\kaggle_restart_log.txt -Tail 4"
pause
