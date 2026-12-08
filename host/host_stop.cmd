@echo off
rem Stops the camera skeleton service on the GPU computer; run over SSH by "Stop presentation.cmd".
powershell -NoProfile -Command "$p = Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | Where-Object { $_.CommandLine -like '*camera_skeletons.py*' }; $p | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }; if ($p) { 'Camera skeleton service stopped.' } else { 'Camera skeleton service was not running.' }"
