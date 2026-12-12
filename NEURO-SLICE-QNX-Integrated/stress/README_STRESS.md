# QNX four-worker stress tests

Each test starts four OS worker threads. Each worker represents a separate ECU
and dispatches its own jobs. At every dispatch, a ready emergency job takes
priority over background work. Within each priority, the scheduler chooses
the earliest deadline. A worker rechecks the queue after each work chunk of
up to 100 microseconds of requested CPU time. When emergency work takes over,
the dispatcher saves the interrupted job's remaining work. The job can resume
when there is no higher-priority job and its deadline has not expired.
The dispatch log identifies each interruption and its two jobs.

The 100 microsecond setting controls requested work per chunk. Actual wall
time on the VM depends on the QNX scheduler and host. This is application-level
preemption between work chunks. The program uses ordinary worker threads.

## Run on vm3 in Momentics

1. Import this ZIP with **File > Import > General > Existing Projects into
   Workspace** and select **NEURO-SLICE-QNX-Stress-SDP8**. The new project name
   allows the original budget replay project to stay in your workspace.
2. Start the QNX VM and select **vm3**. On the QNX console, run
   `mkdir -p /tmp/neuro-slice` once if the folder does not exist.
3. Open **Run > Run Configurations > C/C++ QNX Application**. Select
   **NEURO-SLICE stress model (x86-64)**. In **Main**, select **vm3** and
   choose **Disable auto build**. Leave **Upload executable to target** on
   in the **Upload** tab. Press **Apply**, then **Run**.
4. Check the Console against the expected model results below.
5. Select **NEURO-SLICE stress live (x86-64)**, select **vm3**, disable
   auto build, and run it. This executes the same inputs with measured QNX
   wall time and per-thread CPU time. Its results may vary with VM scheduling.

Both launch configurations generate their workloads internally. The model
launch uses `model all /tmp/neuro-slice/stress_model` and the live launch uses
`live all /tmp/neuro-slice/stress_live`. To run one load, replace `all` with
`light`, `medium`, `heavy`, or `overload` and use a new output prefix.
The prebuilt AArch64 executable is available at `qnx/bin/ecu_stress-aarch64le`.
For that target, specify the AArch64 binary in a separate launch configuration.

## Expected model results

| Load | Nominal background demand per worker | All deadline failures | Emergency deadline failures | Emergency interruptions |
|---|---:|---:|---:|---:|
| Light | 35% | 0 / 144 | 0 / 24 | 24 |
| Medium | 65% | 0 / 144 | 0 / 24 | 24 |
| Heavy | 95% | 0 / 144 | 0 / 24 | 24 |
| Overload | 125% | 108 / 144 | 0 / 24 | 24 |

The percentages are the work requested by background jobs for one modeled
ECU. Four worker threads share the VM's available CPU cores. That percentage
does not indicate aggregate measured VM load. The first emergency job on
worker 0 shows background job 1 pause, emergency job 2 run, and background
job 1 resume. See `qnx/reference/stress_preemption_example.csv`.

## Verify the CSVs

Each run writes three CSV files on the target.

- `*_jobs.csv` has each job's release, deadline, timing, remaining work, and outcome.
- `*_dispatch.csv` has each chunk's start, end, CPU charge, and interruption marker.
- `*_summary.csv` has totals for each load.

Copy all three files for a run back to the Windows project folder using
Momentics **Target File System Navigator > Copy to > Workspace**. From the
project folder in Windows PowerShell:

```powershell
python qnx/verify_stress.py stress_model --mode model
python qnx/verify_stress.py stress_live --mode live
```

The verifier rebuilds the ready queues from the dispatch trace and checks that
a ready emergency job received priority, the recorded interruption was genuine,
the job either resumed or expired, and the deadline totals match. A passing
live audit checks the data and scheduling order. For a live preemption demo,
also check for positive values of `interruptions` and
`interrupted_jobs_resumed`. Completed-job p99 uses jobs with a finish timestamp.

The deterministic C verification ran on Windows. Both QNX binaries were
cross-compiled with SDP 8.0. The updated live tests are ready to run on vm3.
The original adaptive/fixed budget replay and its launch configurations
remain in this project.
