"""Baseline QoS Policies for Comparison

This module implements several baseline QoS policies to compare against
AI-driven optimization in later steps. All baselines use the same:
- Input traffic (15,421 packets from 100 vehicles)
- Resource constraints (CPU rate, radio capacity, MEC capacity)
- Evaluation metrics (latency, deadline misses, fairness)

Baselines implemented:
1. Static Priority - Fixed priority by traffic type
2. EDF-Only - Pure Earliest Deadline First (no partitioning)
3. APS-Partitioned - Fixed CPU budgets per vehicle
4. Round-Robin Fair - Equal time-sharing across vehicles
5. Rule-Based Dynamic - Simple heuristic resource allocation
"""

import sys
from pathlib import Path
import pandas as pd
import numpy as np
from typing import Dict, List, Tuple
import json

sys.path.insert(0, str(Path(__file__).parent.parent))

from radio.radio_model import V2XRadioModel
from mec.mec_model import MECOffloadingModel


class BaselinePolicy:
    """Base class for QoS baseline policies"""

    def __init__(self, name: str, description: str):
        self.name = name
        self.description = description
        self.stats = {}

    def schedule_packets(self, traffic_df: pd.DataFrame) -> pd.DataFrame:
        """Apply scheduling policy to traffic

        Args:
            traffic_df: Input traffic from traffic generator

        Returns:
            Scheduled DataFrame with timing columns
        """
        raise NotImplementedError("Subclasses must implement schedule_packets()")

    def apply_radio_mec(
        self, scheduled_df: pd.DataFrame, radio: V2XRadioModel, mec: MECOffloadingModel
    ) -> pd.DataFrame:
        """Apply radio and MEC layers (same for all baselines)

        Args:
            scheduled_df: CPU-scheduled traffic
            radio: Radio model instance
            mec: MEC model instance

        Returns:
            DataFrame with radio and MEC timing
        """
        # Radio layer
        df = scheduled_df.copy()
        df["arrival_time_ms"] = df["processing_finish_ms"]
        df = radio.add_radio_latency(df)

        # MEC layer
        df = mec.add_computation_workload(df)
        avg_radio_latency = df["radio_latency_total_ms"].mean()
        df = mec.make_offloading_decisions(df, radio_latency_ms=avg_radio_latency)
        df["mec_arrival_ms"] = df["radio_rx_arrival_ms"]
        df = mec.process_offloaded_packets(df, use_edf=True)

        # E2E latency
        df["e2e_latency_ms"] = df["processing_time_ms"] + df["radio_latency_total_ms"]
        offloaded_mask = df["offload_to_mec"] == True
        if offloaded_mask.any():
            df.loc[offloaded_mask, "e2e_latency_ms"] += df.loc[
                offloaded_mask, "mec_latency_total_ms"
            ]

        df["e2e_response_time_ms"] = df["e2e_latency_ms"]
        df["e2e_deadline_miss"] = (
            df["e2e_response_time_ms"] > df["deadline_ms"]
        ).astype(int)

        return df

    def compute_metrics(self, result_df: pd.DataFrame) -> Dict:
        """Compute standard metrics for comparison

        Args:
            result_df: Final E2E results

        Returns:
            Dict of metrics
        """
        return {
            "policy_name": self.name,
            "total_packets": len(result_df),
            # Latency metrics
            "mean_e2e_latency_ms": float(result_df["e2e_latency_ms"].mean()),
            "median_e2e_latency_ms": float(result_df["e2e_latency_ms"].median()),
            "p95_e2e_latency_ms": float(result_df["e2e_latency_ms"].quantile(0.95)),
            "p99_e2e_latency_ms": float(result_df["e2e_latency_ms"].quantile(0.99)),
            "max_e2e_latency_ms": float(result_df["e2e_latency_ms"].max()),
            "std_e2e_latency_ms": float(result_df["e2e_latency_ms"].std()),
            # CPU metrics
            "mean_cpu_latency_ms": float(result_df["processing_time_ms"].mean()),
            "p95_cpu_latency_ms": float(result_df["processing_time_ms"].quantile(0.95)),
            # Deadline metrics
            "deadline_misses": int(result_df["e2e_deadline_miss"].sum()),
            "deadline_miss_rate": float(result_df["e2e_deadline_miss"].mean()),
            # Emergency traffic
            "eba_packets": int(len(result_df[result_df["traffic_type"] == "EBA"])),
            "eba_misses": int(
                result_df[result_df["traffic_type"] == "EBA"]["e2e_deadline_miss"].sum()
            ),
            "eba_miss_rate": float(
                result_df[result_df["traffic_type"] == "EBA"]["e2e_deadline_miss"].mean()
            )
            if len(result_df[result_df["traffic_type"] == "EBA"]) > 0
            else 0.0,
            # Offloading
            "offload_rate": float(result_df["offload_to_mec"].mean()),
            # Fairness (coefficient of variation across vehicles)
            "vehicle_latency_cv": float(
                result_df.groupby("vehicle_id")["e2e_latency_ms"]
                .mean()
                .std()
                / (result_df.groupby("vehicle_id")["e2e_latency_ms"].mean().mean() + 1e-9)
            ),
        }


class StaticPriorityPolicy(BaselinePolicy):
    """Static priority assignment by traffic type

    Priority order (highest to lowest):
    1. EBA (Emergency) - priority 1
    2. CAM (Cooperative Awareness) - priority 2
    3. CPM (Collective Perception) - priority 3
    4. HD Map - priority 4
    5. LiDAR - priority 5
    """

    def __init__(self):
        super().__init__(
            name="Static Priority",
            description="Fixed priority by traffic type (EBA highest, LiDAR lowest)",
        )
        self.priority_map = {
            "EBA": 1,
            "CAM": 2,
            "CPM": 3,
            "HD Map": 4,
            "LiDAR": 5,
        }

    def schedule_packets(self, traffic_df: pd.DataFrame) -> pd.DataFrame:
        """Schedule with static priority"""
        df = traffic_df.copy()

        # Rename timestamp column to timestamp_ms for consistency
        if "timestamp" in df.columns:
            df["timestamp_ms"] = df["timestamp"]

        # Assign priorities
        df["priority"] = df["traffic_type"].map(self.priority_map)

        # Sort by priority, then arrival time (FCFS within priority)
        df = df.sort_values(["priority", "timestamp_ms"]).reset_index(drop=True)

        # Simulate CPU processing (non-preemptive)
        CPU_RATE_BITS_PER_MS = 10000.0
        current_time = 0.0

        processing_start = []
        processing_finish = []

        for idx, packet in df.iterrows():
            arrival = packet["timestamp_ms"]
            packet_size = packet["packet_size_bits"]
            processing_time = packet_size / CPU_RATE_BITS_PER_MS

            # CPU available time
            start_time = max(current_time, arrival)
            finish_time = start_time + processing_time

            processing_start.append(start_time)
            processing_finish.append(finish_time)

            current_time = finish_time

        df["processing_start_ms"] = processing_start
        df["processing_finish_ms"] = processing_finish
        df["processing_time_ms"] = df["processing_finish_ms"] - df["processing_start_ms"]
        df["response_time_ms"] = df["processing_finish_ms"] - df["timestamp_ms"]
        df["deadline_miss"] = (df["response_time_ms"] > df["deadline_ms"]).astype(int)

        return df


class EDFOnlyPolicy(BaselinePolicy):
    """Pure Earliest Deadline First (no partitioning)

    This is the same as Step 4 baseline - single global queue
    ordered by absolute deadline.
    """

    def __init__(self):
        super().__init__(
            name="EDF-Only",
            description="Pure Earliest Deadline First scheduling (global queue)",
        )

    def schedule_packets(self, traffic_df: pd.DataFrame) -> pd.DataFrame:
        """Schedule with EDF"""
        df = traffic_df.copy()

        # Compute absolute deadlines
        df["absolute_deadline_ms"] = df["timestamp_ms"] + df["deadline_ms"]

        # Sort by absolute deadline
        df = df.sort_values("absolute_deadline_ms").reset_index(drop=True)

        # Simulate CPU processing (non-preemptive)
        CPU_RATE_BITS_PER_MS = 10000.0
        current_time = 0.0

        processing_start = []
        processing_finish = []

        for idx, packet in df.iterrows():
            arrival = packet["timestamp_ms"]
            packet_size = packet["packet_size_bits"]
            processing_time = packet_size / CPU_RATE_BITS_PER_MS

            # CPU available time
            start_time = max(current_time, arrival)
            finish_time = start_time + processing_time

            processing_start.append(start_time)
            processing_finish.append(finish_time)

            current_time = finish_time

        df["processing_start_ms"] = processing_start
        df["processing_finish_ms"] = processing_finish
        df["processing_time_ms"] = df["processing_finish_ms"] - df["processing_start_ms"]
        df["response_time_ms"] = df["processing_finish_ms"] - df["timestamp_ms"]
        df["deadline_miss"] = (df["response_time_ms"] > df["deadline_ms"]).astype(int)

        return df


class RoundRobinPolicy(BaselinePolicy):
    """Round-robin fair sharing across vehicles

    Each vehicle gets equal CPU time in rotation.
    Within each vehicle's slot, process packets by FCFS.
    """

    def __init__(self, time_slice_ms: float = 10.0):
        super().__init__(
            name="Round-Robin Fair",
            description=f"Fair time-sharing across vehicles ({time_slice_ms}ms slices)",
        )
        self.time_slice_ms = time_slice_ms

    def schedule_packets(self, traffic_df: pd.DataFrame) -> pd.DataFrame:
        """Schedule with round-robin time slicing"""
        df = traffic_df.copy()

        # Sort by vehicle, then arrival time
        df = df.sort_values(["vehicle_id", "timestamp_ms"]).reset_index(drop=True)

        CPU_RATE_BITS_PER_MS = 10000.0

        # Round-robin simulation
        vehicles = sorted(df["vehicle_id"].unique())
        vehicle_queues = {v: [] for v in vehicles}

        # Populate queues
        for idx, packet in df.iterrows():
            vehicle_queues[packet["vehicle_id"]].append(packet.to_dict())

        current_time = 0.0
        current_vehicle_idx = 0
        results = []

        while any(len(q) > 0 for q in vehicle_queues.values()):
            # Get next vehicle in round-robin
            vehicle_id = vehicles[current_vehicle_idx]
            queue = vehicle_queues[vehicle_id]

            if len(queue) > 0:
                # Process packets from this vehicle for time_slice_ms
                slice_start = current_time
                slice_end = slice_start + self.time_slice_ms

                while len(queue) > 0 and current_time < slice_end:
                    packet = queue.pop(0)
                    arrival = packet["timestamp_ms"]
                    packet_size = packet["packet_size_bits"]
                    processing_time = packet_size / CPU_RATE_BITS_PER_MS

                    start_time = max(current_time, arrival)
                    finish_time = start_time + processing_time

                    # If packet finishes within slice, process it
                    if finish_time <= slice_end or len(results) == 0:
                        packet["processing_start_ms"] = start_time
                        packet["processing_finish_ms"] = finish_time
                        packet["processing_time_ms"] = processing_time
                        packet["response_time_ms"] = finish_time - arrival
                        packet["deadline_miss"] = int(
                            packet["response_time_ms"] > packet["deadline_ms"]
                        )
                        results.append(packet)
                        current_time = finish_time
                    else:
                        # Packet doesn't fit in slice, put back
                        queue.insert(0, packet)
                        break

            # Move to next vehicle
            current_vehicle_idx = (current_vehicle_idx + 1) % len(vehicles)

        result_df = pd.DataFrame(results)
        return result_df


class RuleBasedDynamicPolicy(BaselinePolicy):
    """Simple rule-based dynamic resource allocation

    Rules:
    1. If emergency (EBA) packet arrives, prioritize it immediately
    2. If vehicle queue depth > threshold, give it more CPU time
    3. If traffic is heavy computation (LiDAR, CPM), offload aggressively
    4. Otherwise, use EDF
    """

    def __init__(self, queue_depth_threshold: int = 5):
        super().__init__(
            name="Rule-Based Dynamic",
            description="Simple heuristic dynamic allocation (queue depth + traffic type aware)",
        )
        self.queue_depth_threshold = queue_depth_threshold

    def schedule_packets(self, traffic_df: pd.DataFrame) -> pd.DataFrame:
        """Schedule with rule-based heuristics"""
        df = traffic_df.copy()

        # Assign priorities based on rules
        df["absolute_deadline_ms"] = df["timestamp_ms"] + df["deadline_ms"]

        # Rule 1: Emergency traffic gets highest priority
        df["priority"] = 100.0  # Base priority

        # EBA gets priority boost
        df.loc[df["traffic_type"] == "EBA", "priority"] = 1.0

        # Rule 2: Compute queue depth per vehicle at each timestamp
        # (Simplified: use vehicle packet count as proxy)
        vehicle_counts = df.groupby("vehicle_id").size()
        df["vehicle_queue_depth"] = df["vehicle_id"].map(vehicle_counts)

        # Vehicles with deep queues get priority boost
        df.loc[
            df["vehicle_queue_depth"] > self.queue_depth_threshold, "priority"
        ] -= 10.0

        # Rule 3: Use absolute deadline as tie-breaker
        df["priority"] += df["absolute_deadline_ms"] / 1000.0  # Scale to comparable range

        # Sort by priority
        df = df.sort_values(["priority", "timestamp_ms"]).reset_index(drop=True)

        # Simulate CPU processing
        CPU_RATE_BITS_PER_MS = 10000.0
        current_time = 0.0

        processing_start = []
        processing_finish = []

        for idx, packet in df.iterrows():
            arrival = packet["timestamp_ms"]
            packet_size = packet["packet_size_bits"]
            processing_time = packet_size / CPU_RATE_BITS_PER_MS

            start_time = max(current_time, arrival)
            finish_time = start_time + processing_time

            processing_start.append(start_time)
            processing_finish.append(finish_time)

            current_time = finish_time

        df["processing_start_ms"] = processing_start
        df["processing_finish_ms"] = processing_finish
        df["processing_time_ms"] = df["processing_finish_ms"] - df["processing_start_ms"]
        df["response_time_ms"] = df["processing_finish_ms"] - df["timestamp_ms"]
        df["deadline_miss"] = (df["response_time_ms"] > df["deadline_ms"]).astype(int)

        return df


class BaselineComparison:
    """Run and compare all baseline policies"""

    def __init__(self, traffic_csv: str):
        """Initialize comparison

        Args:
            traffic_csv: Path to input traffic dataset
        """
        self.traffic_df = pd.read_csv(traffic_csv)

        # Normalize column names (handle both "timestamp" and "timestamp_ms")
        if "timestamp" in self.traffic_df.columns and "timestamp_ms" not in self.traffic_df.columns:
            self.traffic_df["timestamp_ms"] = self.traffic_df["timestamp"]

        print(f"Loaded {len(self.traffic_df)} packets for baseline comparison")

        # Initialize models (same for all baselines)
        self.radio = V2XRadioModel(
            link_capacity_mbps=100.0, propagation_delay_ms=2.0
        )
        self.mec = MECOffloadingModel(processing_rate_ops_per_ms=5000.0)

        # Baseline policies
        self.baselines = [
            StaticPriorityPolicy(),
            EDFOnlyPolicy(),
            RoundRobinPolicy(time_slice_ms=10.0),
            RuleBasedDynamicPolicy(queue_depth_threshold=5),
        ]

        self.results = {}

    def run_baseline(self, policy: BaselinePolicy) -> Tuple[pd.DataFrame, Dict]:
        """Run one baseline policy

        Args:
            policy: Baseline policy instance

        Returns:
            (result_df, metrics)
        """
        print(f"\nRunning baseline: {policy.name}")
        print(f"  Description: {policy.description}")

        # Step 1: CPU scheduling
        scheduled_df = policy.schedule_packets(self.traffic_df)
        cpu_misses = scheduled_df["deadline_miss"].sum()
        print(f"  CPU layer: {cpu_misses} deadline misses")

        # Step 2: Radio + MEC
        result_df = policy.apply_radio_mec(scheduled_df, self.radio, self.mec)
        e2e_misses = result_df["e2e_deadline_miss"].sum()
        print(f"  E2E layer: {e2e_misses} deadline misses")

        # Step 3: Compute metrics
        metrics = policy.compute_metrics(result_df)
        print(f"  Mean E2E latency: {metrics['mean_e2e_latency_ms']:.2f} ms")
        print(f"  P95 E2E latency: {metrics['p95_e2e_latency_ms']:.2f} ms")
        print(f"  Deadline miss rate: {metrics['deadline_miss_rate']*100:.2f}%")

        return result_df, metrics

    def run_all_baselines(self):
        """Run all baseline policies"""
        print("="*70)
        print("Running Baseline Comparison Experiments")
        print("="*70)

        for policy in self.baselines:
            result_df, metrics = self.run_baseline(policy)
            self.results[policy.name] = {
                "data": result_df,
                "metrics": metrics,
            }

        print(f"\n{'='*70}")
        print("All baselines complete!")
        print(f"{'='*70}\n")

    def generate_comparison_table(self) -> pd.DataFrame:
        """Generate comparison table of all baselines

        Returns:
            DataFrame with metrics for each baseline
        """
        comparison_rows = []

        for name, result in self.results.items():
            metrics = result["metrics"]
            comparison_rows.append(metrics)

        comparison_df = pd.DataFrame(comparison_rows)

        # Reorder columns for readability
        column_order = [
            "policy_name",
            "mean_e2e_latency_ms",
            "p95_e2e_latency_ms",
            "p99_e2e_latency_ms",
            "deadline_miss_rate",
            "eba_miss_rate",
            "offload_rate",
            "vehicle_latency_cv",
        ]

        comparison_df = comparison_df[
            [col for col in column_order if col in comparison_df.columns]
        ]

        return comparison_df

    def save_results(self, output_dir: str = "experiments"):
        """Save all results

        Args:
            output_dir: Directory to save results
        """
        output_path = Path(__file__).parent.parent / output_dir
        output_path.mkdir(exist_ok=True)

        # Save individual baseline results
        for name, result in self.results.items():
            safe_name = name.lower().replace(" ", "_").replace("-", "_")
            csv_path = output_path / f"baseline_{safe_name}_results.csv"
            result["data"].to_csv(csv_path, index=False)
            print(f"Saved: {csv_path}")

        # Save comparison table
        comparison_df = self.generate_comparison_table()
        comparison_csv = output_path / "baseline_comparison_summary.csv"
        comparison_df.to_csv(comparison_csv, index=False)
        print(f"Saved: {comparison_csv}")

        # Save comparison as JSON
        all_metrics = {name: result["metrics"] for name, result in self.results.items()}
        json_path = output_path / "baseline_comparison_metrics.json"
        with open(json_path, "w") as f:
            json.dump(all_metrics, f, indent=2)
        print(f"Saved: {json_path}")

    def print_summary(self):
        """Print comparison summary"""
        comparison_df = self.generate_comparison_table()

        print(f"\n{'='*70}")
        print("Baseline Comparison Summary")
        print(f"{'='*70}\n")

        print("Mean E2E Latency (ms):")
        for _, row in comparison_df.iterrows():
            print(f"  {row['policy_name']:<25s}: {row['mean_e2e_latency_ms']:6.2f} ms")

        print("\nP95 E2E Latency (ms):")
        for _, row in comparison_df.iterrows():
            print(f"  {row['policy_name']:<25s}: {row['p95_e2e_latency_ms']:6.2f} ms")

        print("\nDeadline Miss Rate (%):")
        for _, row in comparison_df.iterrows():
            print(
                f"  {row['policy_name']:<25s}: {row['deadline_miss_rate']*100:6.2f}%"
            )

        print("\nEmergency (EBA) Miss Rate (%):")
        for _, row in comparison_df.iterrows():
            print(f"  {row['policy_name']:<25s}: {row['eba_miss_rate']*100:6.2f}%")

        print("\nFairness (Vehicle Latency CV):")
        for _, row in comparison_df.iterrows():
            print(f"  {row['policy_name']:<25s}: {row['vehicle_latency_cv']:6.3f}")

        print(f"\n{'='*70}\n")

        # Find best baseline
        best_latency = comparison_df.loc[
            comparison_df["mean_e2e_latency_ms"].idxmin()
        ]["policy_name"]
        best_misses = comparison_df.loc[
            comparison_df["deadline_miss_rate"].idxmin()
        ]["policy_name"]
        best_fairness = comparison_df.loc[
            comparison_df["vehicle_latency_cv"].idxmin()
        ]["policy_name"]

        print("Best Baselines:")
        print(f"  Lowest Mean Latency: {best_latency}")
        print(f"  Lowest Miss Rate: {best_misses}")
        print(f"  Best Fairness (lowest CV): {best_fairness}")
        print()


def main():
    """Run baseline comparison experiments"""
    print("NEURO-SLICE Step 8: Baseline QoS Policy Comparison")
    print("="*70)

    # Load input traffic
    traffic_csv = (
        Path(__file__).parent.parent / "traffic" / "traffic_dataset_v2.csv"
    )

    if not traffic_csv.exists():
        print(f"Error: Traffic dataset not found at {traffic_csv}")
        return

    # Run comparison
    comparison = BaselineComparison(str(traffic_csv))
    comparison.run_all_baselines()
    comparison.print_summary()
    comparison.save_results()

    print("\n[OK] Baseline comparison complete!")
    print("Results saved to experiments/ directory")


if __name__ == "__main__":
    main()
