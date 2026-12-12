#!/bin/sh
set -eu
cd "$(dirname "$0")"
mkdir -p bin
qcc -Vgcc_ntox86_64 -std=c99 -O2 -Wall -Wextra -Werror ecu_replay.c ../controller/qnx_budget_replay.c -o bin/ecu_replay-x86_64
qcc -Vgcc_ntoaarch64le -std=c99 -O2 -Wall -Wextra -Werror ecu_replay.c ../controller/qnx_budget_replay.c -o bin/ecu_replay-aarch64le
