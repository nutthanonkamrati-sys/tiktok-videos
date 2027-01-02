@echo off
rem Starts the render worker on this laptop. Close this window to stop.
title Rendering (close this window to stop)
set AUTORENDER_DEVICE=TUF
:again
"C:\Program Files\Blender Foundation\Blender 5.3\blender.exe" -b -P "%USERPROFILE%\Documents\autorender\worker.py"
if %errorlevel%==75 goto again
pause
