@echo off
rem Kokoro speech on the GPU computer, in Docker Desktop (it must be running in the signed-in session there).
rem   host_kokoro.cmd start <image>   starts the container ite-kokoro (creates it the first time), port 8880 on this computer only
rem   host_kokoro.cmd stop            stops it
rem   host_kokoro.cmd state <image>   prints DOCKER_MISSING, DOCKER_NOT_RUNNING, IMAGE_MISSING, RUNNING or STOPPED
rem Exit codes: 0 done, 2 Docker missing, 3 Docker not running, 4 image missing, 5 the container did not start.
setlocal
set DOCKER=docker
where docker >nul 2>&1 || set DOCKER="%ProgramFiles%\Docker\Docker\resources\bin\docker.exe"
if not "%DOCKER%"=="docker" if not exist %DOCKER% (echo DOCKER_MISSING & exit /b 2)
%DOCKER% version --format "{{.Server.Version}}" >nul 2>&1 || (echo DOCKER_NOT_RUNNING & exit /b 3)
if /i "%1"=="stop" (
  %DOCKER% stop ite-kokoro >nul 2>&1
  echo STOPPED
  exit /b 0
)
if "%~2"=="" (echo No image given. & exit /b 1)
if /i "%1"=="state" (
  %DOCKER% image inspect %2 >nul 2>&1 || (echo IMAGE_MISSING & exit /b 4)
  for /f %%S in ('%DOCKER% inspect -f "{{.State.Running}}" ite-kokoro 2^>nul') do if "%%S"=="true" (echo RUNNING & exit /b 0)
  echo STOPPED
  exit /b 0
)
if /i "%1"=="start" (
  %DOCKER% image inspect %2 >nul 2>&1 || (echo IMAGE_MISSING & exit /b 4)
  %DOCKER% start ite-kokoro >nul 2>&1 || %DOCKER% run -d --name ite-kokoro --gpus all -p 127.0.0.1:8880:8880 %2 >nul || (echo START_FAILED & exit /b 5)
  echo RUNNING
  exit /b 0
)
echo Unknown command: %1
exit /b 1
