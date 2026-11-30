@echo off
title Boring - joinfiles
"%~dp0..\..\..\.venv\Scripts\joinfiles.exe" "%~1"
echo.
echo Closing in 60 seconds...
ping -n 61 127.0.0.1 >nul
