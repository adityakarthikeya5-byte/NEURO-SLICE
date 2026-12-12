"""Run a non-preemptive EDF CPU scheduling baseline for NEURO-SLICE Step 4.

This is a synthetic simulation. CPU capacity is a model assumption, not a
measurement from a real vehicle ECU.
"""

import heapq
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd


CPU_RATE_BITS_PER_MS = 10000
TIME_BIN_MS = 10.0

PROJECT_ROOT = Path(__file__).resolve().parent.parent
TRAFFIC_DATASET_PATH = PROJECT_ROOT / "traffic" / "traffic_dataset_v2.csv"
OUTPUT_DIRECTORY = Path(__file__).resolve().parent
RESULTS_PATH = OUTPUT_DIRECTORY / "edf_processed_dataset.csv"
QUEUEING_PLOT_PATH = OUTPUT_DIRECTORY / "edf_queueing_time_over_time.png"
MISSES_PLOT_PATH = OUTPUT_DIRECTORY / "edf_deadline_misses_over_time.png"
RESPONSE_PLOT_PATH = OUTPUT_DIRECTORY / "edf_response_time_by_traffic_type.png"

REQUIRED_COLUMNS = [
    "timestamp", "vehicle_id", "traffic_type", "event_type", "event_id",
    "packet_size_bits", "deadline_ms", "priority",
]
TRAFFIC_TYPE_ORDER = ["CAM", "LiDAR", "CPM", "HD Map", "EBA"]


def load_traffic_dataset(input_path=TRAFFIC_DATASET_PATH):
    """Load the Step 3 dataset and verify its required packet fields."""
    if not input_path.exists():
        raise FileNotFoundError(
            f"Step 3 dataset was not found: {input_path}. "
            "Run traffic/traffic_generator.py first."
        )
    traffic = pd.read_csv(input_path)
    missing_columns = set(REQUIRED_COLUMNS) - set(traffic.columns)
    if missing_columns:
        raise ValueError(f"Traffic dataset is missing columns: {sorted(missing_columns)}")
    return traffic


def calculate_absolute_deadlines(traffic):
    """Add arrival time and absolute deadline fields to the packet dataset."""
    scheduled = traffic.copy()
    scheduled["arrival_time_ms"] = scheduled["timestamp"].astype(float)
    scheduled["absolute_deadline_ms"] = (
        scheduled["arrival_time_ms"] + scheduled["deadline_ms"]
    )
    scheduled["_original_order"] = range(len(scheduled))
    return scheduled


def calculate_processing_time(packet_size_bits):
    """Return synthetic CPU processing time for one packet."""
    return packet_size_bits / CPU_RATE_BITS_PER_MS


def schedule_vehicle_edf(vehicle_packets):
    """Schedule one vehicle with non-preemptive EDF.

    Heap order is absolute deadline, arrival time, higher priority, then
    original dataset order. Packets enter the heap only after arrival.
    """
    arrivals = vehicle_packets.sort_values(
        ["arrival_time_ms", "_original_order"], kind="stable"
    ).to_dict("records")
    ready_queue = []
    scheduled_records = []
    current_time = 0.0
    next_arrival = 0

    while next_arrival < len(arrivals) or ready_queue:
        if not ready_queue:
            current_time = max(current_time, arrivals[next_arrival]["arrival_time_ms"])

        while (
            next_arrival < len(arrivals)
            and arrivals[next_arrival]["arrival_time_ms"] <= current_time
        ):
            packet = arrivals[next_arrival]
            heapq.heappush(
                ready_queue,
                (
                    packet["absolute_deadline_ms"],
                    packet["arrival_time_ms"],
                    -packet["priority"],
                    packet["_original_order"],
                    packet,
                ),
            )
            next_arrival += 1

        _, _, _, _, packet = heapq.heappop(ready_queue)
        processing_start = current_time
        processing_time = calculate_processing_time(packet["packet_size_bits"])
        processing_finish = processing_start + processing_time

        packet["processing_start_ms"] = processing_start
        packet["processing_time_ms"] = processing_time
        packet["processing_finish_ms"] = processing_finish
        packet["queueing_time_ms"] = processing_start - packet["arrival_time_ms"]
        packet["response_time_ms"] = processing_finish - packet["arrival_time_ms"]
        packet["deadline_miss"] = int(
            processing_finish > packet["absolute_deadline_ms"]
        )
        scheduled_records.append(packet)
        current_time = processing_finish

    return pd.DataFrame(scheduled_records)


def process_all_vehicles(traffic):
    """Run one independent EDF CPU queue for every vehicle."""
    scheduled = calculate_absolute_deadlines(traffic)
    processed_vehicles = [
        schedule_vehicle_edf(vehicle_packets)
        for _, vehicle_packets in scheduled.groupby("vehicle_id", sort=False)
    ]
    results = pd.concat(processed_vehicles, ignore_index=True)
    return results.sort_values(
        ["vehicle_id", "processing_start_ms"], kind="stable"
    ).drop(columns="_original_order").reset_index(drop=True)


def calculate_metrics(results):
    """Return overall EDF metrics for the synthetic workload."""
    emergency = results[results["event_type"] != "normal"]
    return {
        "vehicles": results["vehicle_id"].nunique(),
        "packets": len(results),
        "average_queueing_time": results["queueing_time_ms"].mean(),
        "maximum_queueing_time": results["queueing_time_ms"].max(),
        "average_response_time": results["response_time_ms"].mean(),
        "maximum_response_time": results["response_time_ms"].max(),
        "deadline_misses": int(results["deadline_miss"].sum()),
        "deadline_miss_rate": results["deadline_miss"].mean(),
        "emergency_packets": len(emergency),
        "emergency_deadline_misses": int(emergency["deadline_miss"].sum()),
        "emergency_deadline_miss_rate": emergency["deadline_miss"].mean(),
    }


def analyze_emergency_events(results):
    """Summarize each Step 3 emergency burst using its event ID."""
    emergency = results[results["event_id"].notna()]
    return (
        emergency.groupby(["event_id", "event_type", "vehicle_id"], as_index=False)
        .agg(
            packets=("event_id", "size"),
            deadline_misses=("deadline_miss", "sum"),
            maximum_response_time_ms=("response_time_ms", "max"),
        )
        .sort_values("event_id")
    )


def print_statistics(results, metrics, event_summary):
    """Print EDF metrics, traffic-type misses, event summaries, and samples."""
    print("NEURO-SLICE Step 4: Non-preemptive EDF scheduling baseline")
    print(f"Number of vehicles: {metrics['vehicles']}")
    print(f"Total packets: {metrics['packets']}")
    print(f"Total packets processed: {metrics['packets']}")
    print(f"Average queueing time: {metrics['average_queueing_time']:.3f} ms")
    print(f"Maximum queueing time: {metrics['maximum_queueing_time']:.3f} ms")
    print(f"Average response time: {metrics['average_response_time']:.3f} ms")
    print(f"Maximum response time: {metrics['maximum_response_time']:.3f} ms")
    print(f"Number of deadline misses: {metrics['deadline_misses']}")
    print(f"Deadline miss rate: {metrics['deadline_miss_rate']:.2%}")
    print(f"Number of emergency packets: {metrics['emergency_packets']}")
    print(f"Emergency deadline misses: {metrics['emergency_deadline_misses']}")
    print(f"Emergency deadline miss rate: {metrics['emergency_deadline_miss_rate']:.2%}")

    by_type = (
        results.groupby("traffic_type")
        .agg(packets=("traffic_type", "size"), deadline_misses=("deadline_miss", "sum"))
        .reindex(TRAFFIC_TYPE_ORDER, fill_value=0)
    )
    by_type["miss_rate"] = by_type["deadline_misses"] / by_type["packets"]
    print("\nDeadline misses by traffic type:")
    print(by_type)
    print("\nEmergency-event summary:")
    print(event_summary.to_string(index=False))
    print("\nFirst ten packets scheduled for vehicle_001:")
    columns = [
        "arrival_time_ms", "traffic_type", "event_type",
        "absolute_deadline_ms", "processing_start_ms",
        "processing_finish_ms", "deadline_miss",
    ]
    print(results[results["vehicle_id"] == "vehicle_001"].head(10)[columns].to_string(index=False))


def save_results(results, output_path=RESULTS_PATH):
    """Save EDF scheduling results without changing the Step 3 dataset."""
    results.to_csv(output_path, index=False)


def plot_results(results):
    """Create EDF queueing, deadline-miss, and response-time plots."""
    plt.figure(figsize=(10, 5))
    plt.scatter(results["arrival_time_ms"], results["queueing_time_ms"], s=8, alpha=0.35)
    plt.title("EDF Queueing Time Over Time")
    plt.xlabel("Time (ms)")
    plt.ylabel("Queueing Time (ms)")
    plt.grid(alpha=0.3)
    plt.tight_layout()
    plt.savefig(QUEUEING_PLOT_PATH, dpi=150)
    plt.close()

    bins = range(0, int(results["arrival_time_ms"].max()) + 11, int(TIME_BIN_MS))
    misses = (
        results.assign(time_bin=pd.cut(results["arrival_time_ms"], bins=bins, right=False))
        .groupby("time_bin", observed=False)["deadline_miss"].sum()
    )
    plt.figure(figsize=(10, 5))
    plt.bar(list(bins)[:-1], misses, width=TIME_BIN_MS, align="edge")
    plt.title("EDF Deadline Misses Over Time")
    plt.xlabel("Time (ms)")
    plt.ylabel("Number of deadline misses")
    plt.grid(axis="y", alpha=0.3)
    plt.tight_layout()
    plt.savefig(MISSES_PLOT_PATH, dpi=150)
    plt.close()

    response = results.groupby("traffic_type")["response_time_ms"].mean().reindex(TRAFFIC_TYPE_ORDER)
    plt.figure(figsize=(8, 5))
    plt.bar(response.index, response.values)
    plt.title("Response Time by Traffic Type")
    plt.xlabel("Traffic type")
    plt.ylabel("Average response time (ms)")
    plt.grid(axis="y", alpha=0.3)
    plt.tight_layout()
    plt.savefig(RESPONSE_PLOT_PATH, dpi=150)
    plt.close()


def main():
    """Load Step 3 traffic, run EDF, save results, and show metrics."""
    traffic = load_traffic_dataset()
    results = process_all_vehicles(traffic)
    metrics = calculate_metrics(results)
    event_summary = analyze_emergency_events(results)
    save_results(results)
    print_statistics(results, metrics, event_summary)
    plot_results(results)
    print(f"\nInput dataset read: {TRAFFIC_DATASET_PATH}")
    print(f"EDF results saved to: {RESULTS_PATH}")


if __name__ == "__main__":
    main()
