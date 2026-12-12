"""Generate synthetic normal and safety-event traffic for NEURO-SLICE Step 3.

The event probabilities, burst sizes, packet timing, and deadlines in this
file are simulation assumptions. They are not real vehicle measurements.
"""

from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd


# Simulation configuration (milliseconds unless noted otherwise).
NUM_VEHICLES = 100
SIMULATION_DURATION_MS = 1000.0
RANDOM_SEED = 42

# Emergency-event simulation assumptions.
EMERGENCY_EVENT_PROBABILITY = 0.05
MIN_EMERGENCY_BURST = 3
MAX_EMERGENCY_BURST = 8
EMERGENCY_PACKET_INTERVAL_MS = 1.0
EMERGENCY_EVENT_TYPES = (
    "emergency_braking",
    "collision_warning",
    "lane_departure_warning",
    "emergency_maneuver",
)

TIME_BIN_MS = 10.0

OUTPUT_DIRECTORY = Path(__file__).resolve().parent
DATASET_PATH = OUTPUT_DIRECTORY / "traffic_dataset_v2.csv"
PLOT_PATH = OUTPUT_DIRECTORY / "emergency_events_over_time.png"

TRAFFIC_PROFILES = {
    "CAM": {"packet_size_bits": 16000, "deadline_ms": 20, "priority": 2, "period_ms": 16.67},
    "LiDAR": {"packet_size_bits": 96000, "deadline_ms": 50, "priority": 3, "period_ms": 12.5},
    "CPM": {"packet_size_bits": 12000, "deadline_ms": 10, "priority": 4, "period_ms": 100.0},
    "HD Map": {"packet_size_bits": 96000, "deadline_ms": 500, "priority": 1, "period_ms": 250.0},
    "EBA": {"packet_size_bits": 2000, "deadline_ms": 3, "priority": 5},
}

COLUMNS = [
    "timestamp",
    "vehicle_id",
    "traffic_type",
    "event_type",
    "event_id",
    "packet_size_bits",
    "deadline_ms",
    "priority",
]


def generate_periodic_traffic(vehicle_id, traffic_type, profile, duration_ms):
    """Return normal periodic packets for one traffic stream and vehicle."""
    timestamps = np.arange(0.0, duration_ms, profile["period_ms"])
    return [
        {
            "timestamp": round(float(timestamp), 3),
            "vehicle_id": vehicle_id,
            "traffic_type": traffic_type,
            "event_type": "normal",
            "event_id": np.nan,
            "packet_size_bits": profile["packet_size_bits"],
            "deadline_ms": profile["deadline_ms"],
            "priority": profile["priority"],
        }
        for timestamp in timestamps
    ]


def create_emergency_burst(vehicle_id, event_type, event_id, event_start, burst_size):
    """Create one short, high-priority EBA burst for a safety event."""
    profile = TRAFFIC_PROFILES["EBA"]
    return [
        {
            "timestamp": round(event_start + packet_index * EMERGENCY_PACKET_INTERVAL_MS, 3),
            "vehicle_id": vehicle_id,
            "traffic_type": "EBA",
            "event_type": event_type,
            "event_id": event_id,
            "packet_size_bits": profile["packet_size_bits"],
            "deadline_ms": profile["deadline_ms"],
            "priority": profile["priority"],
        }
        for packet_index in range(burst_size)
    ]


def generate_emergency_events(vehicle_id, rng, duration_ms, event_number):
    """Generate zero or one rare emergency event for a vehicle."""
    if rng.random() >= EMERGENCY_EVENT_PROBABILITY:
        return [], event_number

    burst_size = int(rng.integers(MIN_EMERGENCY_BURST, MAX_EMERGENCY_BURST + 1))
    burst_duration = (burst_size - 1) * EMERGENCY_PACKET_INTERVAL_MS
    event_start = float(rng.uniform(0.0, duration_ms - burst_duration))
    event_type = str(rng.choice(EMERGENCY_EVENT_TYPES))
    event_number += 1
    event_id = f"E{event_number:03d}"

    return (
        create_emergency_burst(
            vehicle_id, event_type, event_id, event_start, burst_size
        ),
        event_number,
    )


def generate_traffic():
    """Generate normal traffic plus occasional safety-event packet bursts."""
    rng = np.random.default_rng(RANDOM_SEED)
    packets = []
    event_number = 0

    for vehicle_number in range(1, NUM_VEHICLES + 1):
        vehicle_id = f"vehicle_{vehicle_number:03d}"
        for traffic_type in ("CAM", "LiDAR", "CPM", "HD Map"):
            packets.extend(
                generate_periodic_traffic(
                    vehicle_id,
                    traffic_type,
                    TRAFFIC_PROFILES[traffic_type],
                    SIMULATION_DURATION_MS,
                )
            )

        emergency_packets, event_number = generate_emergency_events(
            vehicle_id, rng, SIMULATION_DURATION_MS, event_number
        )
        packets.extend(emergency_packets)

    return pd.DataFrame(packets, columns=COLUMNS).sort_values(
        "timestamp", kind="stable"
    ).reset_index(drop=True)


def save_dataset(dataframe, output_path=DATASET_PATH):
    """Save the Step 3 synthetic dataset without overwriting Step 1 output."""
    dataframe.to_csv(output_path, index=False)


def print_event_statistics(dataframe):
    """Print counts for normal traffic and emergency-event bursts."""
    emergency_packets = dataframe[dataframe["event_type"] != "normal"]
    print("NEURO-SLICE Step 3: Safety-event traffic generation complete")
    print(f"Number of vehicles: {NUM_VEHICLES}")
    print(f"Simulation duration: {SIMULATION_DURATION_MS:g} ms")
    print(f"Total number of packets: {len(dataframe)}")
    print("\nPacket count by traffic type:")
    print(dataframe["traffic_type"].value_counts())
    print("\nPacket count by event type:")
    print(dataframe["event_type"].value_counts())
    print(f"\nUnique emergency events: {emergency_packets['event_id'].nunique()}")
    print("Packets in each emergency event:")
    print(emergency_packets.groupby("event_id").size())
    print("\nSample emergency packets:")
    print(emergency_packets.head())


def plot_emergency_events(dataframe, output_path=PLOT_PATH):
    """Plot emergency-packet counts in 10 ms bins to make bursts visible."""
    emergency_packets = dataframe[dataframe["event_type"] != "normal"]
    bin_edges = np.arange(0.0, SIMULATION_DURATION_MS + TIME_BIN_MS, TIME_BIN_MS)
    packet_counts, _ = np.histogram(emergency_packets["timestamp"], bins=bin_edges)

    plt.figure(figsize=(10, 5))
    plt.bar(bin_edges[:-1], packet_counts, width=TIME_BIN_MS, align="edge", edgecolor="black")
    plt.title("Emergency Packets Over Simulation Time")
    plt.xlabel("Time (ms)")
    plt.ylabel("Number of emergency packets")
    plt.grid(axis="y", alpha=0.3)
    plt.tight_layout()
    plt.savefig(output_path, dpi=150)
    plt.close()


def main():
    """Generate, save, summarize, and plot Step 3 safety-event traffic."""
    traffic = generate_traffic()
    save_dataset(traffic)
    print_event_statistics(traffic)
    plot_emergency_events(traffic)
    print(f"\nDataset saved to: {DATASET_PATH}")
    print(f"Emergency-event plot saved to: {PLOT_PATH}")


if __name__ == "__main__":
    main()
