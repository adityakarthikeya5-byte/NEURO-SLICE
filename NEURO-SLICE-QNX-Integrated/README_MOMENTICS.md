FINAL PACKAGE: Start with START_HERE_FINAL.txt and QNX_RESULTS.txt.
The earlier package instructions below are retained for reference.

# NEURO-SLICE QNX integrated replay (SDP 8)

This is a source update of the original Momentics project. No old executable or old workload is used by default. The original datasets/reference outputs are archived in legacy/ for historical comparison only. The original verifier is only for those historical fixtures. The C scheduler still uses application-level EDF and software CPU budgets on one worker; it is not native QNX priority/APS scheduling. The time limit is now 30 s. New binaries must be built using your installed QNX SDP. No QNX target is available to the package author.

## On simulation laptop (Windows)
Extract this ZIP to Downloads, then open PowerShell inside the extracted NEURO-SLICE-QNX-Integrated folder. Run:

```
python tools/prepare_network.py "..\simulations\sumo\four_slice_received.csv"
Compress-Archive -Path qnx\data -DestinationPath "$HOME\Downloads\QNX-network-data.zip" -Force
```
Send both the project ZIP and QNX-network-data.zip to teammate. Data ZIP contains data/; extract under qnx/ in the project. No old Python workload is substituted for missing network CSV. Use a fresh data folder for a different network policy/run. The static baseline is chosen to match the existing SUMO braking replay. To evaluate PPO instead, supply the actual dynamic_ppo_received.csv from ns-3, use a separate output directory, and label accordingly. Do not mix traces.

The bridge preserves network packet IDs in packet_map.csv and creates sorted sequential job IDs. Numeric vehicle IDs map to the seven names in the ns-3 source. Each destination has its own workload; EDGE is a separate edge-server replay, not a vehicle ECU. Non-EBA traffic in this scenario is uplink to EDGE; follower workloads contain EBA only. Missing packets never become ECU jobs. CPU work uses the original Python model's 10,000 bits/ms with configured packet sizes (synthetic work, not measured application processing). The original class deadline is reused as a *separate* local CPU budget; end-to-end deadlines remain transmit time + original class deadline and are checked independently in the report. Late arrivals are not converted into successful end-to-end outcomes. CPU adaptive budget uses previous 10 ms observed demand with a 10% minimum per class; it is a new causal heuristic, not PPO radio shares. Fixed budget remains original 20/50/10/20. This is offline replay, not live network integration.

## On teammate laptop
1. Extract project and data ZIP as above. In Momentics: File > Import > General > Existing Projects into Workspace, select extracted project. Internal project name is NEURO-SLICE-QNX-Integrated. Keep original project as backup.
2. In SDP-initialized terminal, from project root run `qnx\build_qnx.bat` (Windows CMD) or `sh qnx/build_qnx.sh` (Linux). This builds x86-64 and AArch64; if only x86-64 installed, use `qcc -Vgcc_ntox86_64 -std=c99 -O2 -Wall -Wextra -Werror qnx/ecu_replay.c controller/qnx_budget_replay.c -o qnx/bin/ecu_replay-x86_64` instead. Use appropriate binary for VM. Do not use old prebuilt executable.
3. Connect existing QNX VM in Momentics. Create writable /tmp/neuro-slice on target. For each endpoint (start Follower_1), copy its workload.csv and budgets.csv to /tmp/neuro-slice via Target File System Navigator. Create a C/C++ QNX Application run configuration, select project, target and freshly built binary qnx/bin/ecu_replay-x86_64, disable auto build if using manually built binary.
4. Run each of the following argument strings, one at a time:
```
model fixed /tmp/neuro-slice/workload.csv /tmp/neuro-slice/budgets.csv /tmp/neuro-slice/model_fixed
model adaptive /tmp/neuro-slice/workload.csv /tmp/neuro-slice/budgets.csv /tmp/neuro-slice/model_adaptive
live fixed /tmp/neuro-slice/workload.csv /tmp/neuro-slice/budgets.csv /tmp/neuro-slice/live_fixed
live adaptive /tmp/neuro-slice/workload.csv /tmp/neuro-slice/budgets.csv /tmp/neuro-slice/live_adaptive
```
5. Copy all generated *_jobs.csv and *_windows.csv to host results/Follower_1/. Repeat for other followers and optionally EDGE (label as edge workload); use results/<endpoint>/ for each, do not overwrite prior endpoint. Save target OS/version evidence and console screenshots. Live means local synthetic worker timing, not network streaming. Expected counts depend on actual network trace; no promised improvement.
6. On host, from project root run `python tools/export_report.py qnx/data results --target "QNX VM SDP8 x86_64"` (change label to actual target). Send qnx_status.json, results folder and target evidence back. Do not label Linux/Windows tests as QNX.

## Dashboard
Copy qnx_status.json into Windows NEURO-SLICE/simulations/sumo/ and refresh existing dashboard. Its QNX section displays imported JSON. This reports per-endpoint ECU latency and deadline outcomes, including end-to-end deadline failures among received packets only. Network delivery failures remain in existing network comparison, not included in this conditional metric. No claim of live closed loop or collision safety. Existing SUMO braking replay remains independent of QNX until a subsequent command replay integration is implemented.
