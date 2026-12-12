@echo off
setlocal
where qcc >nul 2>nul
if errorlevel 1 (
  echo Source qnxsdp-env.bat before running this build. 1>&2
  exit /b 1
)
pushd "%~dp0"
if not exist bin mkdir bin
qcc -Vgcc_ntox86_64 -std=c99 -O2 -Wall -Wextra -Werror ecu_replay.c ../controller/qnx_budget_replay.c -o bin/ecu_replay-x86_64
if errorlevel 1 goto :failed
qcc -Vgcc_ntoaarch64le -std=c99 -O2 -Wall -Wextra -Werror ecu_replay.c ../controller/qnx_budget_replay.c -o bin/ecu_replay-aarch64le
if errorlevel 1 goto :failed
popd
exit /b 0
:failed
popd
exit /b 1
