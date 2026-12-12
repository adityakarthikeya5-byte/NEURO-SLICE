"""Simulate independent FCFS ECU CPU queues for NEURO-SLICE Step 2.

This is a synthetic CPU-processing model. The CPU rate is a configurable
simulation assumption, not a measurement of real QNX or ECU performance.
"""

from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd


# Simulation assumption: CPU capacity in bits processed per millisecond.
CPU_RATE_BITS_PER_MS = 10000
TIME_BIN_MS = 10.0

PROJECT_ROOT = Path(__file__).resolve().parent.parent
TRAFFIC_DATASET_PATH = PROJECT_ROOT / "traffic" / "traffic_dataset.csv"
PROCESSED_DATASET_PATH = PROJECT_ROOT / "ecu_processed_dataset.csv"
PLOT_PATH = PROJECT_ROOT / "ecu_queueing_time_over_time.png"

TRAFFIC_COLUMNS = [
    "timestamp",
    "vehicle_id",
    "traffic_type",
    "packet_size_bits",
    "deadline_ms",
    "priority",
]
ECU_COLUMNS = [
    "arrival_time_ms",
    "processing_start_ms",
    "processing_time_ms",
    "processing_finish_ms",
    "queueing_time_ms",
]


def load_traffic_dataset(input_path=TRAFFIC_DATASET_PATH):
    """Load and validate the synthetic traffic dataset from Step 1."""
    if not input_path.exists():
        raise FileNotFoundError(
            f"Traffic dataset was not found: {input_path}\n"
            "Run traffic/traffic_generator.py before running this processor."
        )

    traffic = pd.read_csv(input_path)
    missing_columns = set(TRAFFIC_COLUMNS) - set(traffic.columns)
    if missing_columns:
        raise ValueError(f"Traffic dataset is missing columns: {sorted(missing_columns)}")

    return traffic


def calculate_processing_time(packet_size_bits):
    """Calculate CPU processing time using the configured simulation rate."""
    return packet_size_bits / CPU_RATE_BITS_PER_MS


def process_vehicle_packets(vehicle_packets):
    """Process one vehicle's packets with a single-server FCFS CPU queue."""
    processed_packets = vehicle_packets.sort_values("timestamp", kind="stable").copy()
    cpu_available_time = 0.0

    arrivals = []
    starts = []
    processing_times = []
    finishes = []
    queueing_times = []

    for packet in processed_packets.itertuples(index=False):
        arrival_time = float(packet.timestamp)
        processing_time = calculate_processing_time(packet.packet_size_bits)
        processing_start = max(arrival_time, cpu_available_time)
        processing_finish = processing_start + processing_time
        queueing_time = processing_start - arrival_time

        arrivals.append(arrival_time)
        starts.append(processing_start)
        processing_times.append(processing_time)
        finishes.append(processing_finish)
        queueing_times.append(queueing_time)
        cpu_available_time = processing_finish

    processed_packets["arrival_time_ms"] = arrivals
    processed_packets["processing_start_ms"] = starts
    processed_packets["processing_time_ms"] = processing_times
    processed_packets["processing_finish_ms"] = finishes
    processed_packets["queueing_time_ms"] = queueing_times
    return processed_packets


def process_all_vehicles(traffic):
    """Process packets with one independent FCFS queue for every vehicle."""
    processed_by_vehicle = [
        process_vehicle_packets(vehicle_packets)
        for _, vehicle_packets in traffic.groupby("vehicle_id", sort=False)
    ]
    return pd.concat(processed_by_vehicle, ignore_index=True).sort_values(
        "timestamp", kind="stable"
    ).reset_index(drop=True)


def save_processed_dataset(processed_traffic, output_path=PROCESSED_DATASET_PATH):
    """Save the original packet fields and calculated ECU fields as a CSV."""
    processed_traffic.to_csv(output_path, index=False)


def print_statistics(processed_traffic):
    """Print a compact summary of the CPU-processing simulation."""
    print("NEURO-SLICE Step 2: ECU CPU-processing simulation")
    print(f"Number of vehicles processed: {processed_traffic['vehicle_id'].nunique()}")
    print(f"Number of packets processed: {len(processed_traffic)}")
    print(f"CPU processing rate: {CPU_RATE_BITS_PER_MS:,} bits/ms (simulation assumption)")
    print(
        "Average processing time: "
        f"{processed_traffic['processing_time_ms'].mean():.3f} ms"
    )
    print(
        "Average queueing time: "
        f"{processed_traffic['queueing_time_ms'].mean():.3f} ms"
    )
    print(
        "Maximum queueing time: "
        f"{processed_traffic['queueing_time_ms'].max():.3f} ms"
    )
    print("\nFirst five processed packets:")
    print(processed_traffic.head())


def plot_queueing_time(processed_traffic, output_path=PLOT_PATH):
    """Plot each packet's queueing time against its arrival time."""
    plt.figure(figsize=(10, 5))
    plt.scatter(
        processed_traffic["arrival_time_ms"],
        processed_traffic["queueing_time_ms"],
        s=8,
        alpha=0.35,
    )
    plt.title("ECU Queueing Time Over Simulation Time")
    plt.xlabel("Time (ms)")
    plt.ylabel("Queueing Time (ms)")
    plt.grid(alpha=0.3)
    plt.tight_layout()
    plt.savefig(output_path, dpi=150)
    plt.close()


def main():
    """Load traffic, simulate ECU processing, save results, and show a plot."""
    traffic = load_traffic_dataset()
    processed_traffic = process_all_vehicles(traffic)
    save_processed_dataset(processed_traffic)
    print_statistics(processed_traffic)
    plot_queueing_time(processed_traffic)
    print(f"\nRead traffic dataset: {TRAFFIC_DATASET_PATH}")
    print(f"Processed dataset saved to: {PROCESSED_DATASET_PATH}")
    print(f"Queueing-time plot saved to: {PLOT_PATH}")


if __name__ == "__main__":
    main()
