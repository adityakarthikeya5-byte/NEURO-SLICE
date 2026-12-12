"""Verify replay CSVs on the development host using only Python's standard library."""

import argparse
import csv
import json
from math import ceil
from pathlib import Path


HERE = Path(__file__).resolve().parent
CLASSES = ("safety", "perception", "cooperative", "mapping")


def rows(path):
    with path.open(newline="", encoding="utf-8-sig") as stream:
        return list(csv.DictReader(stream))


def require(condition, problem):
    if not condition:
        raise ValueError(problem)


def verify(prefix, mode, policy, data=HERE / "data"):
    workload = rows(data / "workload.csv")
    schedule = rows(data / "budgets.csv")
    jobs = rows(Path(f"{prefix}_jobs.csv"))
    windows = rows(Path(f"{prefix}_windows.csv"))
    require(len(workload) == len(jobs) and jobs and len(windows) % 4 == 0 and windows,
            "Missing job or budget records")
    model = mode == "model"
    charged = [0] * 4
    ledger = [0] * 4
    completed_latencies = []
    alert_latencies = []
    misses = expired = alert_misses = alerts = 0
    for item, job in zip(workload, jobs):
        for name in ("packet_id", "partition", "release_us", "deadline_us", "work_us"):
            require(item[name] == job[name], f"Job field mismatch: {name}")
        part, release, demand, deadline = (
            int(job[k]) for k in ("partition", "release_us", "work_us", "deadline_us")
        )
        safety = part == 0
        alerts += safety
        actual = int(job["cpu_charged_us"])
        charged[part] += actual
        start = int(job["first_start_us"]) if job["first_start_us"] else None
        finish = int(job["finish_us"]) if job["finish_us"] else None
        if start is not None:
            require(release <= start < deadline, "Dispatch start outside job lifetime")
        if finish is None:
            expected_outcome = "expired"
            expired += 1
            require(not job["latency_us"] and 0 <= actual < demand,
                    "Expired job has a latency or complete service")
        else:
            expected_outcome = "on_time" if finish <= deadline else "late"
            require(start is not None and finish >= start, "Invalid completion time")
            require(actual == demand if model else actual >= demand, "Wrong completed service")
            latency = int(job["latency_us"])
            require(latency == finish - release, "Logged latency disagrees with timestamps")
            completed_latencies.append(latency)
            if safety:
                alert_latencies.append(latency)
        require(job["outcome"] == expected_outcome, "Incorrect deadline outcome")
        misses += expected_outcome != "on_time"
        alert_misses += safety and expected_outcome != "on_time"

    prior_end = 0
    overruns = maximum_overrun = 0
    for index in range(0, len(windows), 4):
        group = windows[index:index+4]
        window_num = index // 4
        decision = schedule[min(window_num, len(schedule) - 1)]
        duration = int(decision["window_us"])
        shares = (200, 500, 100, 200) if policy == "fixed" else (
            int(decision[name]) for name in CLASSES
        )
        start, end = prior_end, prior_end + duration
        for part, share in enumerate(shares):
            row = group[part]
            budget = duration * share // 1000
            actual = int(row["charged_us"])
            overrun = max(0, actual - budget)
            require((int(row["start_us"]), int(row["end_us"]), int(row["partition"]),
                     int(row["budget_us"]), int(row["extension"]), int(row["overrun_us"])) ==
                    (start, end, part, budget, int(window_num >= len(schedule)), overrun),
                    "Budget window or overrun differs from exported policy")
            ledger[part] += actual
            overruns += overrun > 0
            maximum_overrun = max(maximum_overrun, overrun)
        prior_end = end
    require(ledger == charged, "Window usage disagrees with job totals")
    if model:
        require(overruns == 0, "Model exceeded a hard budget")
        reference = rows(data / f"expected_{policy}.csv")
        fields = ("packet_id", "finish_us", "outcome")
        require([[job[k] for k in fields] for job in jobs] ==
                [[job[k] for k in fields] for job in reference],
                "C result differs from the Python scheduler reference")

    def p99(values):
        return sorted(values)[ceil(len(values) * 0.99) - 1] if values else None

    return {
        "status": "pass", "mode": mode, "policy": policy, "jobs": len(jobs),
        "deadline_failures": misses, "expired_jobs": expired, "safety_jobs": alerts,
        "safety_deadline_failures": alert_misses, "completed_job_p99_us": p99(completed_latencies),
        "completed_safety_p99_us": p99(alert_latencies), "partition_cpu_us": dict(zip(CLASSES, charged)),
        "windows": len(windows) // 4, "budget_overruns": overruns, "max_budget_overrun_us": maximum_overrun,
        "exact_python_match": model,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", type=Path)
    parser.add_argument("--mode", choices=("model", "live"), required=True)
    parser.add_argument("--policy", choices=("adaptive", "fixed"), required=True)
    args = parser.parse_args()
    print(json.dumps(verify(args.prefix, args.mode, args.policy), indent=2))


if __name__ == "__main__":
    main()
