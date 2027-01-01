@echo off
rem One-time setup: installs the Kaggle tool and checks the render notebook every 4 hours (restarts it if it stopped).
if not exist "%USERPROFILE%\.kaggle\kaggle.json" (echo Put kaggle.json in %USERPROFILE%\.kaggle first, then run this again. & pause & exit /b)
where python >nul 2>nul || (echo Installing Python... & winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements)
where python >nul 2>nul || (echo Python was just installed: close this window and double-click this file again. & pause & exit /b)
python -m pip install --user --upgrade kaggle
if not exist "%USERPROFILE%\Documents\autorender" mkdir "%USERPROFILE%\Documents\autorender"
curl -s -o "%USERPROFILE%\Documents\autorender\kaggle_restart.py" https://raw.githubusercontent.com/nutthanonkamrati-sys/tiktok-videos/main/tools/kaggle_restart.py
for /f "delims=" %%p in ('where python') do (set PY=%%p & goto :got)
:got
schtasks /create /tn "Kaggle render restart" /tr "\"%PY:~0,-1%\" \"%USERPROFILE%\Documents\autorender\kaggle_restart.py\"" /sc hourly /mo 4 /f
python "%USERPROFILE%\Documents\autorender\kaggle_restart.py"
echo.
echo Done. Last lines of the log:
powershell -command "Get-Content $env:USERPROFILE\Documents\autorender\kaggle_restart_log.txt -Tail 4"
pause
