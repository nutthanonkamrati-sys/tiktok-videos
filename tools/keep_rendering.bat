@echo off
rem Keeps the render worker running: if Blender closes for any reason, it opens again after 20 seconds.
rem Put this file in the same folder as "Start render.bat" and double-click THIS one from now on.
title Keep rendering (close this window to stop)
cd /d "%~dp0"
if not exist "Start render.bat" (echo Put this file in the same folder as "Start render.bat" first. & pause & exit /b)
:again
echo %date% %time%  starting the render worker
cmd /c call "Start render.bat" < nul
echo %date% %time%  the worker closed, starting it again in 20 seconds >> "restart log.txt"
echo The worker closed. Starting it again in 20 seconds...
timeout /t 20 /nobreak > nul
goto again
