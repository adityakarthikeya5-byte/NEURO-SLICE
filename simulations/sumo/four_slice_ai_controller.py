import csv
import json
import math
import torch
import numpy as np
import pandas as pd

from train_ppo_v3 import (
    ActorCritic, evaluate,
    CLASSES, NAMES, WINDOW
)

torch.set_num_threads(1)

df = pd.read_csv("four_slice_offered.csv")
pred = pd.read_csv("four_slice_predictions.csv")

packets = []

for t, c, b, d in df[
    ["timestamp", "traffic_type",
     "packet_size_bits", "deadline_ms"]
].itertuples(index=False, name=None):

    packets.append((
        int(math.floor(t + 1e-8)),
        CLASSES.index(c),
        int(b),
        int(d)
    ))

forecasts = {
    int(t): np.asarray(v, dtype=np.float32)
    for t, *v in pred[
        ["timestamp_ms",
         *["predicted_" + s for s in NAMES]]
    ].itertuples(index=False, name=None)
}

assert all(
    np.isfinite(x).all()
    for x in forecasts.values()
)

model = ActorCritic()

checkpoint = torch.load(
    "sumo_ppo_v3.pt",
    map_location="cpu",
    weights_only=False
)

model.load_state_dict(
    checkpoint["model_state_dict"]
)

model.eval()

spec = (packets, 1000, 13000, forecasts, 9000)

policies = {
    "equal": (4, True),
    "fixed_perception": (1, True),
    "heuristic": ("heuristic", True),
    "ppo": ("PPO", True),
    "ppo_no_guard": ("PPO", False)
}

results = {}

for name, (policy, guard) in policies.items():

    metrics, log = evaluate(
        spec, model, policy, guard
    )

    results[name] = metrics

    print("\nPOLICY:", name)
    print("Generated:", metrics["generated"])
    print("On time:", metrics["on_time"])
    print("Missed:", metrics["missed"])
    print("Pending:", metrics["pending"])
    print("Miss rate:", metrics["miss_rate_percent"])
    print("Actions:", metrics["actions"])
    print("EBA:", metrics["by_class"]["EBA"])

    with open(
        "four_slice_" + name + "_actions.csv",
        "w", newline=""
    ) as f:

        writer = csv.writer(f)

        writer.writerow([
            "timestamp_ms",
            "selected_action",
            *[s+"_requested_share" for s in NAMES],
            "emergency_guard_ms",
            *[s+"_effective_share" for s in NAMES]
        ])

        writer.writerows(log)

with open("four_slice_ai_results.json", "w") as f:
    json.dump(results, f, indent=2)

print("\nFOUR-SLICE AI EVALUATION COMPLETED")
print("No model retraining performed")
print("Offline queue replay, not measured 5G performance")
