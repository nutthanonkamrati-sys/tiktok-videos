@echo off
rem One-time setup for the GTX 1660 PC: downloads the render files, asks for the GitHub key in Notepad, puts a start icon on the desktop.
title Render setup
set "R=https://raw.githubusercontent.com/nutthanonkamrati-sys/tiktok-videos/f391f60d7f9029979c790045e9c5551ccc34c3dd"
set "D=%USERPROFILE%\Documents\autorender"
if not exist "%D%" mkdir "%D%"
curl -s -f -L -o "%D%\cacert.pem" %R%/ipad/cacert.pem || goto bad
curl -s -f -L -o "%D%\worker.py" %R%/ipad/worker.py || goto bad
set "DESK=%USERPROFILE%\Desktop"
if exist "%USERPROFILE%\OneDrive\Desktop\" set "DESK=%USERPROFILE%\OneDrive\Desktop"
curl -s -f -L -o "%DESK%\StartRender1660.bat" %R%/tools/StartRender1660.bat || goto bad
echo.
echo FILES DOWNLOADED.
if exist "%D%\key.txt" goto go
echo.
echo Notepad opens now. Click Yes, paste the GitHub key, press Ctrl+S, close Notepad.
start "" notepad "%D%\key.txt"
echo THEN come back to this window and press any key.
pause >nul
if not exist "%D%\key.txt" (echo The key was not saved. Run this setup again. & pause & exit /b)
:go
echo Starting. Next time just double-click StartRender1660 on the desktop.
call "%DESK%\StartRender1660.bat"
exit /b
:bad
echo A download failed. Check the internet and run this setup again.
pause
