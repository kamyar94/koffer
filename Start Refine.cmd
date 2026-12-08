@echo off
rem Starts Refine on the GPU computer (see refine_service.py).
title Start Refine
set PY=D:\Caches\venvs\instanthmr_quest3\Scripts\python.exe
if not exist "%PY%" set PY=python
"%PY%" "%~dp0refine_service.py" start
pause
