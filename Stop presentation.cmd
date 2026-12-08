@echo off
rem Stops every service Start presentation started, on the GPU computer and on this laptop.
title Stop presentation
set PY=D:\Caches\venvs\instanthmr_quest3\Scripts\python.exe
if not exist "%PY%" set PY=python
"%PY%" "%~dp0stop_presentation.py" %*
pause
