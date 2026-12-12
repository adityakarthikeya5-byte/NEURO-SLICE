
from pathlib import Path
import sys
import pandas as pd

BASE = Path(__file__).resolve().parent
ROOT = BASE.parent.parent

sys.path.insert(0, str(ROOT / "traffic"))

from traffic_generator import (
    TRAFFIC_PROFILES,
    COLUMNS,
    generate_periodic_traffic,
    create_emergency_burst
)

# Load SUMO mobility data
mobility = pd.read_csv(BASE / "vehicle_data.csv")

packets = []

print("=" * 55)
print("NEURO-SLICE: SUMO V2X BRIDGE")
print("=" * 55)

# Generate periodic packets for each active vehicle
for vehicle_id, data in mobility.groupby("vehicle_id"):

    start_ms = data["time_s"].min() * 1000
    end_ms = data["time_s"].max() * 1000

    duration_ms = end_ms - start_ms

    for traffic_type in ["CAM", "LiDAR", "CPM", "HD Map"]:

        generated = generate_periodic_traffic(
            vehicle_id,
            traffic_type,
            TRAFFIC_PROFILES[traffic_type],
            duration_ms
        )

        for packet in generated:
            packet["timestamp"] = round(
                packet["timestamp"] + start_ms, 3
            )

        packets.extend(generated)

# Generate emergency packets from SUMO braking events
emergencies = mobility[
    mobility["event"] == "EBA_TRIGGER"
]

for event_number, (_, row) in enumerate(
    emergencies.iterrows(), start=1
):

    vehicle_id = row["vehicle_id"]
    event_time = row["time_s"] * 1000

    emergency_packets = create_emergency_burst(
        vehicle_id,
        "emergency_braking",
        f"E{event_number:03d}",
        event_time,
        5
    )

    packets.extend(emergency_packets)

    print("\nEmergency event detected")
    print("Vehicle:", vehicle_id)
    print("Event time:", event_time, "ms")
    print("EBA packets generated: 5")

# Sort and save all generated packets
traffic = pd.DataFrame(
    packets, columns=COLUMNS
)

traffic = traffic.sort_values(
    "timestamp", kind="stable"
).reset_index(drop=True)

output = BASE / "sumo_v2x_traffic.csv"

traffic.to_csv(output, index=False)

print("\nSimulation vehicles:",
      mobility["vehicle_id"].nunique())

print("Total V2X packets:", len(traffic))

print("\nPacket distribution:")
print(traffic["traffic_type"].value_counts())

print("\nEmergency events:", len(emergencies))

print("\nOutput saved:", output)
print("\nV2X BRIDGE COMPLETED SUCCESSFULLY")
