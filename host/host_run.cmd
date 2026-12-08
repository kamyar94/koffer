@echo off
rem Runs the camera skeleton service on the GPU computer; started over SSH by "Start presentation.cmd".
for %%I in ("%~dp0..") do set ROOT=%%~fI
set HF_HOME=%ROOT%\huggingface
set HF_HUB_OFFLINE=1
set RF_HOME=%ROOT%\roboflow\models
rem A copy still running would hold the GPU.
powershell -NoProfile -Command "Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | Where-Object { $_.CommandLine -like '*camera_skeletons.py*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"
cd /d "%ROOT%\InstantHMR"
"%ROOT%\venv\Scripts\python.exe" -u "%ROOT%\app\camera_skeletons.py" --instanthmr "%ROOT%\InstantHMR" --data "%ROOT%\data" %*
