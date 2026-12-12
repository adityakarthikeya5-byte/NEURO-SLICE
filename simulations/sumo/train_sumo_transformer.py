
from pathlib import Path
import sys
import json
import numpy as np
import pandas as pd
import torch
from dataclasses import asdict

BASE = Path(__file__).resolve().parent
ROOT = BASE.parent.parent

sys.path.insert(0, str(ROOT / "predictor"))

from transformer_predictor import (
    PredictionConfig,
    TrafficPredictor,
    TrafficSequenceDataset,
    naive_baseline,
    moving_average_baseline,
    compute_baseline_metrics
)

print("=" * 60)
print("NEURO-SLICE: SUMO TRANSFORMER TRAINING")
print("=" * 60)

df = pd.read_csv(
    BASE / "sumo_v2x_traffic.csv",
    dtype={"event_id": "string"}
)

config = PredictionConfig()
config.num_epochs = 10

predictor = TrafficPredictor(config)

# Aggregate packets into continuous 10 ms windows
df["time_window"] = (
    df["timestamp"] // config.time_window_ms
).astype(int)

windows = pd.RangeIndex(
    0, int(df["time_window"].max()) + 1
)

features = df.groupby("time_window").agg(
    packet_count=("packet_size_bits", "count"),
    total_bits=("packet_size_bits", "sum"),
    avg_packet_size=("packet_size_bits", "mean"),
    avg_deadline=("deadline_ms", "mean")
)

features = features.reindex(
    windows, fill_value=0
).fillna(0)

counts = df.groupby(
    ["time_window", "traffic_type"]
).size().unstack(fill_value=0)

counts = counts.reindex(windows, fill_value=0)

for traffic_type in predictor.traffic_type_encoder:
    features[f"count_{traffic_type}"] = (
        counts[traffic_type]
        if traffic_type in counts.columns
        else 0
    )

values = features.to_numpy(dtype=np.float32)

# Split chronologically before normalization
n = len(values)
train_end = int(n * 0.70)
val_end = int(n * 0.85)

mean = values[:train_end].mean(axis=0)
std = values[:train_end].std(axis=0)
std = np.where(std < 1e-8, 1.0, std)

predictor.scaler_mean = mean
predictor.scaler_std = std

normalized = (values - mean) / std

def make_dataset(data):
    sequences = []
    targets = []

    length = config.sequence_length
    horizon = config.prediction_horizon

    for i in range(len(data) - length - horizon + 1):
        sequences.append(data[i:i + length])
        targets.append(
            data[i + length:i + length + horizon]
        )

    return TrafficSequenceDataset(
        np.array(sequences),
        np.array(targets)
    )

train = make_dataset(normalized[:train_end])
val = make_dataset(normalized[train_end:val_end])
test = make_dataset(normalized[val_end:])

print("Total packets:", len(df))
print("Time windows:", len(values))
print("Features:", len(features.columns))
print("Training sequences:", len(train))
print("Validation sequences:", len(val))
print("Testing sequences:", len(test))

# Train the original Transformer
history = predictor.train(
    train, val, len(features.columns)
)

metrics = predictor.evaluate(test)

# Compare against conventional predictors
test_x = test.sequences.numpy()
test_y = test.targets.numpy()

naive_metrics = compute_baseline_metrics(
    naive_baseline(test_x),
    test_y,
    "Naive Persistence"
)

moving_metrics = compute_baseline_metrics(
    moving_average_baseline(test_x),
    test_y,
    "Moving Average"
)

# Save trained model
torch.save({
    "model_state_dict": predictor.model.state_dict(),
    "config": asdict(config),
    "num_features": len(features.columns),
    "feature_columns": list(features.columns),
    "scaler_mean": mean.tolist(),
    "scaler_std": std.tolist()
}, BASE / "sumo_transformer.pt")

# Save measured results
results = {
    "total_packets": len(df),
    "training_history": history,
    "transformer": metrics,
    "naive_baseline": naive_metrics,
    "moving_average_baseline": moving_metrics
}

with open(
    BASE / "sumo_prediction_results.json",
    "w"
) as file:
    json.dump(results, file, indent=4)

print("\nFINAL PREDICTION RESULTS")
print("Transformer MAE:", metrics["mae"])
print("Naive MAE:", naive_metrics["mae"])
print("Moving Average MAE:", moving_metrics["mae"])

print("\nModel saved: sumo_transformer.pt")
print("Results saved: sumo_prediction_results.json")
print("TRANSFORMER TRAINING COMPLETED")
