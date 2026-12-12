"""Audit emergency-first scheduling, interrupts, workloads, and timing from CSVs."""

import argparse
import csv
import json
from collections import defaultdict
from math import ceil
from pathlib import Path


LOADS = {"light": 3500, "medium": 6500, "heavy": 9500, "overload": 12500}
WORKERS = 4
CYCLES = 30


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read(prefix, suffix):
    with Path(f"{prefix}_{suffix}.csv").open(newline="", encoding="utf-8-sig") as stream:
        return list(csv.DictReader(stream))


def optional_int(text):
    return int(text) if text else None


def p99(values):
    return sorted(values)[ceil(len(values) * 0.99) - 1] if values else None


def expected_workload(worker, load):
    for cycle in range(CYCLES):
        release = cycle * 10000 + worker * 150
        yield False, release, release + 20000, LOADS[load]
        if cycle % 5 == 0:
            release += 1350
            yield True, release, release + 3000, 350


def verify(prefix, mode):
    jobs_by_worker = defaultdict(list)
    slices_by_worker = defaultdict(list)
    summary_rows = read(prefix, "summary")
    selected = {r["load"] for r in summary_rows}
    require(selected and selected <= LOADS.keys() and len(selected) == len(summary_rows),
            "Unknown, duplicate, or absent load summary")
    for row in read(prefix, "jobs"):
        jobs_by_worker[row["load"], int(row["worker"])].append(row)
    for row in read(prefix, "dispatch"):
        slices_by_worker[row["load"], int(row["worker"])].append(row)

    expected = {(load, worker) for load in selected for worker in range(WORKERS)}
    require(set(jobs_by_worker) == expected, "Job CSV needs all four distinct workers per load")
    require(set(slices_by_worker) <= expected, "Unexpected worker in dispatch log")
    result = {}
    for summary in summary_rows:
        load = summary["load"]
        counts = dict(workers=WORKERS, jobs=0, deadline_failures=0, emergency_jobs=0,
                      emergency_failures=0, interruptions=0,
                      interrupted_jobs_resumed=0, resumed_interruptions=0)
        emergency_latencies = []
        ordinary_latencies = []
        for worker in range(WORKERS):
            source = jobs_by_worker[load, worker]
            context = f"{load} ECU {worker}"
            expected_jobs = list(expected_workload(worker, load))
            require(len(source) == len(expected_jobs), f"{context}: missing or extra job")
            jobs = {}
            for index, (row, planned) in enumerate(zip(source, expected_jobs), 1):
                emergency, release, deadline, work = (
                    int(row[key]) for key in ("emergency", "release_us", "deadline_us", "work_us")
                )
                require(int(row["job"]) == index and (emergency, release, deadline, work) == planned,
                        f"{context}: workload differs from the recorded stress profile")
                jobs[index] = {
                    "priority": 0 if emergency else 1, "release": release, "deadline": deadline,
                    "remaining": work, "first": None, "finish": None,
                }

            last_end = 0
            previous = 0
            interrupted_jobs = set()
            interruptions_waiting = defaultdict(int)
            resumed_jobs = set()
            for entry in slices_by_worker[load, worker]:
                job_id, start, end, requested, charged, reported, interrupted = (
                    int(entry[key]) for key in ("job", "start_us", "end_us", "requested_us",
                                                "charged_us", "remaining_us", "interrupted_job")
                )
                require(last_end <= start <= end and job_id in jobs,
                        f"{context}: overlapping or invalid dispatch timestamps")
                eligible = [i for i, j in jobs.items()
                            if j["release"] <= start < j["deadline"] and j["remaining"] > 0]
                require(eligible, f"{context}: dispatch has no ready job")
                best = min(eligible, key=lambda i: (jobs[i]["priority"], jobs[i]["deadline"], i))
                require(job_id == best, f"{context}: emergency-first/EDF order violated at {start} us")
                j = jobs[job_id]
                expected_interrupt = (
                    previous if j["priority"] == 0 and previous in eligible
                    and jobs[previous]["priority"] == 1 else 0
                )
                require(interrupted == expected_interrupt, f"{context}: incorrect interruption marker")
                if interrupted:
                    interrupted_jobs.add(interrupted)
                    interruptions_waiting[interrupted] += 1
                    counts["interruptions"] += 1
                if interruptions_waiting[job_id]:
                    resumed_jobs.add(job_id)
                    counts["resumed_interruptions"] += interruptions_waiting.pop(job_id)
                require(requested == min(100, j["remaining"]) and charged >= requested,
                        f"{context}: invalid CPU chunk accounting")
                if mode == "model":
                    require(end - start == charged == requested,
                            f"{context}: model clock does not match CPU work")
                j["remaining"] = max(0, j["remaining"] - charged)
                require(j["remaining"] == reported, f"{context}: wrong remaining work")
                if j["first"] is None:
                    j["first"] = start
                if j["remaining"] == 0:
                    j["finish"] = end
                previous, last_end = job_id, end

            counts["interrupted_jobs_resumed"] += len(interrupted_jobs & resumed_jobs)
            for index, row in enumerate(source, 1):
                j = jobs[index]
                finish = j["finish"]
                outcome = ("expired" if finish is None else
                           "on_time" if finish <= j["deadline"] else "late")
                require(row["outcome"] == outcome and int(row["remaining_us"]) == j["remaining"]
                        and optional_int(row["first_us"]) == j["first"]
                        and optional_int(row["finish_us"]) == finish,
                        f"{context}: job output and dispatch trace disagree for {index}")
                emergency = j["priority"] == 0
                counts["jobs"] += 1
                counts["deadline_failures"] += outcome != "on_time"
                counts["emergency_jobs"] += emergency
                counts["emergency_failures"] += emergency and outcome != "on_time"
                if finish is not None:
                    (emergency_latencies if emergency else ordinary_latencies).append(finish - j["release"])

        require(int(summary["nominal_background_percent"]) == LOADS[load] // 100,
                f"{load}: nominal load disagrees with input workload")
        for key, value in counts.items():
            if key in summary:
                require(int(summary[key]) == value, f"{load}: summary mismatch in {key}")
        if mode == "model":
            require(counts["emergency_failures"] == 0 and counts["interruptions"] > 0
                    and counts["interrupted_jobs_resumed"] > 0,
                    f"{load}: deterministic preemption demonstration failed")
        result[load] = dict(nominal_background_percent=LOADS[load] // 100, **counts,
                            completed_emergency_p99_us=p99(emergency_latencies),
                            completed_background_p99_us=p99(ordinary_latencies))

    if mode == "model" and {"light", "overload"} <= result.keys():
        require(result["overload"]["deadline_failures"] > result["light"]["deadline_failures"],
                "Model overload did not produce extra deadline misses")
    return {"status": "pass", "mode": mode, "loads": result}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", type=Path)
    parser.add_argument("--mode", required=True, choices=("model", "live"))
    args = parser.parse_args()
    print(json.dumps(verify(args.prefix, args.mode), indent=2))


if __name__ == "__main__":
    main()
