"""Independently audit network/ECU records and produce supplemental metrics."""
import argparse
import csv
from itertools import product
import json
from math import ceil
from pathlib import Path
from statistics import mean
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "legacy"))

from verify_replay import CLASSES, require, rows, verify


def latency(values):
    ordered = sorted(values)
    if not ordered:
        return {"n": 0, "mean_us": None, "max_us": None, "p95_us": None, "p99_us": None}
    return {
        "n": len(ordered),
        "mean_us": round(mean(ordered), 3),
        "max_us": ordered[-1],
        "p95_us": ordered[ceil(len(ordered)*.95)-1] if len(ordered) >= 20 else None,
        "p99_us": ordered[ceil(len(ordered)*.99)-1] if len(ordered) >= 100 else None,
    }


def audit(data, results, reference):
    manifest = json.loads((data/"manifest.json").read_text(encoding="utf-8"))
    metrics, commands = [], []
    all_packet_keys = set()
    for endpoint, manifest_counts in sorted(manifest["endpoints"].items()):
        folder = data/endpoint
        workload = rows(folder/"workload.csv")
        packet_map = rows(folder/"packet_map.csv")
        require(len(workload) == len(packet_map) == manifest_counts["received_jobs"],
                f"{endpoint}: workload/mapping/manifest count differs")
        require(sum(m["traffic_type"]=="EBA" for m in packet_map) == manifest_counts["eba_jobs"],
                f"{endpoint}: EBA count mismatch")
        for j, m in zip(workload, packet_map):
            tx, rx, deadline = (int(m[key]) for key in
                                 ("tx_us", "rx_us", "end_to_end_deadline_us"))
            network_key = m["network_packet_id"], endpoint
            require(network_key not in all_packet_keys, "Duplicate packet/receiver")
            all_packet_keys.add(network_key)
            require(m["receiver"] == endpoint and m["job_id"] == j["packet_id"]
                    and rx == int(j["release_us"]) and 0 <= tx <= rx
                    and int(j["deadline_us"]) == rx+(deadline-tx)
                    and m["network_status"] in ("ON_TIME","LATE"), "Invalid packet mapping")
            require(m["traffic_type"] != "EBA" or endpoint.startswith("Follower_"),
                    "EBA escaped the follower workload")
        for mode, policy in product(("model", "live"), ("fixed","adaptive")):
            name = f"{mode}_{policy}"
            prefix = results/endpoint/name
            ledger = verify(prefix, "live", policy, folder)
            jobs = rows(Path(f"{prefix}_jobs.csv"))
            windows = rows(Path(f"{prefix}_windows.csv"))
            if mode == "model":
                require(ledger["budget_overruns"] == 0, f"{prefix}: model overrun")
                if reference:
                    comparable = reference/endpoint/name
                    for suffix in ("jobs","windows"):
                        require(rows(Path(f"{prefix}_{suffix}.csv")) ==
                                rows(Path(f"{comparable}_{suffix}.csv")),
                                f"{prefix}: differs from Windows host model ({suffix})")
            ecu_us, combined_us, network_us = [], [], []
            misses = eba_misses = eba_local_misses = 0
            for row, m in zip(jobs, packet_map):
                tx, rx, deadline = (int(m[key]) for key in
                                     ("tx_us", "rx_us", "end_to_end_deadline_us"))
                finish = int(row["finish_us"]) if row["finish_us"] else None
                eba = m["traffic_type"] == "EBA"
                on_time = finish is not None and finish <= deadline and m["network_status"] == "ON_TIME"
                misses += not on_time
                eba_misses += eba and not on_time
                eba_local_misses += eba and row["outcome"] != "on_time"
                network_us.append(rx-tx)
                if finish is not None:
                    ecu_us.append(finish-rx)
                    combined_us.append(finish-tx)
                    if eba and mode=="live":
                        commands.append({
                            "policy":policy,"receiver":endpoint,"network_packet_id":m["network_packet_id"],
                            "command_time_us":finish,"command":"BRAKE","network_rx_us":rx,
                            "original_deadline_us":deadline,"ecu_outcome":row["outcome"],
                            "end_to_end_on_time":int(on_time),
                        })
            budgets = {}
            for index, part in enumerate(CLASSES):
                subset = [w for w in windows if int(w["partition"])==index]
                budget = sum(int(w["budget_us"]) for w in subset)
                charged = sum(int(w["charged_us"]) for w in subset)
                budgets[part] = {"budget_us":budget, "charged_us":charged,
                                 "charged_pct_of_budget":round(100*charged/budget,3) if budget else None}
            metrics.append(dict(endpoint=endpoint, mode=mode, policy=policy,
                                jobs_received=len(jobs), jobs_completed=len(ecu_us),
                                local_successes=len(jobs)-ledger["deadline_failures"],
                                local_misses=ledger["deadline_failures"],
                                safety_partition_misses=ledger["safety_deadline_failures"],
                                combined_misses_received_only=misses,
                                eba_received=manifest_counts["eba_jobs"],
                                eba_local_misses=eba_local_misses,
                                eba_combined_misses_received_only=eba_misses,
                                ecu_latency=latency(ecu_us),network_latency=latency(network_us),
                                combined_latency=latency(combined_us),
                                budget_overrun_rows=ledger["budget_overruns"],
                                max_budget_overrun_us=ledger["max_budget_overrun_us"],
                                partition_budget_usage=budgets))
    return metrics,commands


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results",type=Path)
    parser.add_argument("--data",type=Path,default=ROOT/"qnx/data")
    parser.add_argument("--host-model-reference",type=Path)
    args=parser.parse_args()
    metrics,commands=audit(args.data,args.results,args.host_model_reference)
    (args.results/"verified_metrics.json").write_text(json.dumps(
        {"status":"pass","network_scope":"received packets only",
         "host_model_crosscheck":args.host_model_reference is not None,"runs":metrics},
        indent=2)+"\n", encoding="utf-8")
    if commands:
        with (args.results/"qnx_braking_commands.csv").open("w",encoding="utf-8",newline="") as f:
            writer=csv.DictWriter(f, fieldnames=list(commands[0]))
            writer.writeheader()
            writer.writerows(sorted(commands,key=lambda r:(r["policy"],r["receiver"],r["command_time_us"])))
    print(f"Verified {len(metrics)} runs and {sum(r['jobs_received'] for r in metrics):,} job rows")
    for r in metrics:
        if r["mode"]=="live":
            print(r["endpoint"],r["policy"],"local",r["local_misses"],
                  "combined",r["combined_misses_received_only"],"CPU mean",r["ecu_latency"]["mean_us"])

if __name__ == "__main__":
    main()
