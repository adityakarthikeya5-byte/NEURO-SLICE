
from pathlib import Path
import sys
import torch
import pandas as pd
import numpy as np

BASE = Path(__file__).resolve().parent
ROOT = BASE.parent.parent

sys.path.insert(0, str(ROOT / "predictor"))

from transformer_predictor import (
    PredictionConfig,
    TransformerTrafficPredictor
)

print("=" * 60)
print("NEURO-SLICE: TRAFFIC PREDICTION BRIDGE")
print("=" * 60)

# Load our trained model
checkpoint = torch.load(
    BASE / "sumo_transformer.pt",
    map_location="cpu",
    weights_only=False
)

config = PredictionConfig(**checkpoint["config"])
columns = checkpoint["feature_columns"]

model = TransformerTrafficPredictor(
    config, checkpoint["num_features"]
)

model.load_state_dict(
    checkpoint["model_state_dict"]
)

model.eval()

mean = np.array(checkpoint["scaler_mean"])
std = np.array(checkpoint["scaler_std"])

# Load SUMO-generated packets
df = pd.read_csv(
    BASE / "ns3_matching_traffic.csv",
    dtype={"event_id": "string"}
)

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

for traffic_type in [
    "EBA", "CAM", "CPM", "HD Map", "LiDAR"
]:
    features[f"count_{traffic_type}"] = (
        counts[traffic_type]
        if traffic_type in counts.columns
        else 0
    )

features = features[columns]

values = features.to_numpy(dtype=np.float32)
normalized = (values - mean) / std

length = config.sequence_length
horizon = config.prediction_horizon

records = []

print("Model loaded successfully")
print("Generating future traffic predictions...")

# Predict using historical windows only
with torch.inference_mode():

    for i in range(length, len(values) - horizon + 1):

        history = torch.tensor(
            normalized[i-length:i],
            dtype=torch.float32
        ).unsqueeze(0)

        prediction = model(history).cpu().numpy()[0]

        prediction = prediction * std + mean
        prediction = np.maximum(prediction, 0)

        forecast = prediction.sum(axis=0)

        result = {
            name: float(forecast[index])
            for index, name in enumerate(columns)
        }

        records.append({
            "timestamp_ms": i * config.time_window_ms,

            "predicted_safety":
                result["count_EBA"] +
                result["count_CAM"],

            "predicted_perception":
                result["count_LiDAR"],

            "predicted_cooperative":
                result["count_CPM"],

            "predicted_mapping":
                result["count_HD Map"],

            "predicted_total_packets":
                result["packet_count"],

            "predicted_total_bits":
                result["total_bits"]
        })

        if len(records) % 1000 == 0:
            print("Predictions generated:", len(records))

output = pd.DataFrame(records)

output.to_csv(
    BASE / "ns3_traffic_predictions.csv",
    index=False
)

print("\nTotal predictions:", len(output))
print("\nSample predictions:")
print(output.head().to_string(index=False))

print("\nOutput saved: ns3_traffic_predictions.csv")
print("PREDICTION BRIDGE COMPLETED SUCCESSFULLY")

