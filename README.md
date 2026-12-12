# NEURO-SLICE | URLLC for connected vehicles

Can an emergency braking alert reach a following vehicle in time when other traffic competes for network capacity and CPU time? NEURO-SLICE examines this question using SUMO traffic, ns-3/5G-LENA radio experiments and QNX 8.0 workload replay.

## Run the recorded demo

With Python 3.11 or newer, run this from the repository root.

```sh
python dashboard/app.py
```

On Windows you can also double-click **RUN_VALIDATED_DASHBOARD.bat**. Open [the local dashboard](http://127.0.0.1:5050). The viewer works with the Python standard library. Keep the terminal open and press Ctrl+C to stop.

1. Open Mission Control and review the network and ECU results.
2. Choose **fixed** and select **Play recorded replay**. Watch the lead vehicle brake at 12 seconds.
3. Repeat with **adaptive** and compare the follower responses in Driver View. The manual emergency brake button starts a separate browser demonstration.

## What the experiment showed

Both recorded 20-second scenarios ended with all three followers stopped and zero collision IDs reported by SUMO. **All three first follower alerts missed the 3 ms end-to-end target in each run.** Completing the local ECU work on time did not recover time already lost in transit.

These are offline experiments using a QNX x86-64 virtual machine. The visualization is schematic. The results establish neither live vehicle safety nor Raspberry Pi performance.

## Explore the evidence

| Stage | Source and results |
| --- | --- |
| Traffic and prediction | [SUMO scenarios, action files and replay summaries](simulations/sumo/) |
| Radio scheduling | [ns-3/5G-LENA C++ source](simulations/ns3/neuro-slice-radio.cc) |
| Compute | [QNX run instructions](NEURO-SLICE-QNX-Integrated/START_HERE_FINAL.txt) and [16 runs covering 42,656 job records](NEURO-SLICE-QNX-Integrated/QNX_RESULTS.txt) |
| Verification | [Dashboard trace hash and packet matching](dashboard/data.py) |

The dashboard reads saved data. Running the experiments again requires separate simulator and QNX SDP installations. Build QNX executables from source. The radio policy experiments and the fixed/adaptive QNX CPU budget comparison are separate experiments.
