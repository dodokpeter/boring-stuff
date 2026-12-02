@echo off
title Boring - summarizator
rem "Send to" target: all selected files arrive as arguments of one call.
"%~dp0..\..\..\.venv\Scripts\summarizator.exe" %*
echo.
echo Closing in 60 seconds...
ping -n 61 127.0.0.1 >nul
