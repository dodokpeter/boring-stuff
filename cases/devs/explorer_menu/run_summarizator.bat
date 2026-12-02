@echo off
title Boring - summarizator
rem Explorer starts this once per selected file - the first one collects the
rem other paths, the rest hand theirs over and exit with code 3 (see issue #85).
"%~dp0..\..\..\.venv\Scripts\summarizator.exe" --collect "%~1"
if %errorlevel%==3 exit /b 0
echo.
echo Closing in 60 seconds...
ping -n 61 127.0.0.1 >nul
