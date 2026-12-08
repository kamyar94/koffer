@echo off
rem Finds the network and the GPU computer, starts every service and opens the status page.
title Start presentation
set PY=D:\Caches\venvs\instanthmr_quest3\Scripts\python.exe
if not exist "%PY%" set PY=python
"%PY%" "%~dp0start_presentation.py" %*
pause
