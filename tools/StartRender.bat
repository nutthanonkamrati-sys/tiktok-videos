@echo off
rem Starts the render worker on this laptop. Close this window (X) to stop: it then stays closed.
rem If Blender itself crashes, it starts again after 20 seconds.
title Rendering (close this window to stop)
set AUTORENDER_DEVICE=TUF
:again
"C:\Program Files\Blender Foundation\Blender 5.3\blender.exe" -b -P "%USERPROFILE%\Documents\autorender\worker.py"
if %errorlevel%==0 goto end
echo Blender closed by itself. Starting again in 20 seconds...
timeout /t 20 /nobreak
goto again
:end
pause
