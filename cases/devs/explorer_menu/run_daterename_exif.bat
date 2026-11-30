@echo off
title Boring - daterename --exif
"%~dp0..\..\..\.venv\Scripts\daterename.exe" --exif "%~1"
echo.
echo Closing in 60 seconds...
ping -n 61 127.0.0.1 >nul
