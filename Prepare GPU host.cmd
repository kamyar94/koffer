@echo off
rem Prepares a Windows computer with an NVIDIA GPU to run the skeleton service and speech (see README.md).
rem Options: --host user@address --root C:\XRE_InstantHMR_Quest3 --label NAME
title Prepare GPU host
set PY=D:\Caches\venvs\instanthmr_quest3\Scripts\python.exe
if not exist "%PY%" set PY=python
"%PY%" "%~dp0prepare_host.py" %*
pause
