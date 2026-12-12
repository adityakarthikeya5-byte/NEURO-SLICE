"""End-to-End Integration: Scheduling + Radio + MEC

This script demonstrates the full pipeline:
1. Load traffic from baseline (Step 1-3)
2. Apply CPU scheduling (EDF or APS from Step 4-5)
3. Add radio communication delays (Step 6)
4. Apply MEC offloading decisions (Step 6)
5. Process offloaded packets at MEC
6. Calculate end-to-end latency

Usage:
    python integration_demo.py
"""

import sys
from pathlib import Path
import pandas as pd
import numpy as np

# Add parent directory to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from radio.radio_model import V2XRadioModel
from mec.mec_model import MECOffloadingModel


def load_scheduled_traffic(scheduler_type="edf"):
    """Load pre-scheduled traffic from Step 4 or Step 5"""
    base_path = Path(__file__).parent.parent / "scheduling"

    if scheduler_type == "edf":
        csv_path = base_path / "edf_processed_dataset.csv"
    else:  # aps
        csv_path = base_path / "aps_processed_dataset.csv"

    if not csv_path.exists():
        raise FileNotFoundError(f"Scheduled traffic not found: {csv_path}")

    df = pd.read_csv(csv_path)
    print(f"Loaded {len(df)} packets from {scheduler_type.upper()} scheduler")
    return df


def add_radio_layer(df, link_capacity_mbps=100.0, propagation_delay_ms=2.0):
    """Add V2X radio communication delays"""
    print(f"\nAdding radio layer (capacity: {link_capacity_mbps} Mbps)...")

    radio = V2XRadioModel(
        link_capacity_mbps=link_capacity_mbps,
        propagation_delay_ms=propagation_delay_ms
    )

    # Radio transmission starts after CPU processing finishes
    df_with_radio = df.copy()
    df_with_radio["arrival_time_ms"] = df["processing_finish_ms"]

    result_df = radio.add_radio_latency(df_with_radio)

    # Merge radio columns back to original dataframe
    radio_cols = [col for col in result_df.columns if col.startswith("radio_")]
    for col in radio_cols:
        df[col] = result_df[col]

    stats = radio.get_statistics()
    print(f"  Radio latency: avg={df['radio_latency_total_ms'].mean():.2f} ms, "
          f"max={df['radio_latency_total_ms'].max():.2f} ms")

    return df, radio


def add_mec_layer(df, processing_rate_ops_per_ms=5000.0):
    """Add MEC offloading and processing"""
    print(f"\nAdding MEC layer (capacity: {processing_rate_ops_per_ms} ops/ms)...")

    mec = MECOffloadingModel(processing_rate_ops_per_ms=processing_rate_ops_per_ms)

    # Add computation workload based on traffic type
    df = mec.add_computation_workload(df)

    # Make offloading decisions
    avg_radio_latency = df["radio_latency_total_ms"].mean()
    df = mec.make_offloading_decisions(df, radio_latency_ms=avg_radio_latency)

    # Process offloaded packets
    # MEC processing starts after radio reception
    df["mec_arrival_ms"] = df["radio_rx_arrival_ms"]
    df = mec.process_offloaded_packets(df, use_edf=True)

    stats = mec.get_statistics()
    print(f"  Offloaded packets: {stats['packets_offloaded']} / {len(df)} "
          f"({stats['offload_rate']*100:.1f}%)")

    if stats['packets_offloaded'] > 0:
        offloaded = df[df["offload_to_mec"] == True]
        print(f"  MEC processing time: avg={offloaded['mec_processing_time_ms'].mean():.2f} ms, "
              f"max={offloaded['mec_processing_time_ms'].max():.2f} ms")

    return df, mec


def calculate_end_to_end_metrics(df):
    """Calculate end-to-end latency metrics"""
    print("\nCalculating end-to-end metrics...")

    # End-to-end latency = CPU + Radio + (MEC if offloaded)
    # For offloaded packets: timestamp → CPU → Radio TX → MEC processing → Radio RX back
    # For local packets: timestamp → CPU → Radio TX → Reception

    df["e2e_latency_ms"] = df["processing_time_ms"] + df["radio_latency_total_ms"]

    # Add MEC latency for offloaded packets
    offloaded_mask = df["offload_to_mec"] == True
    if offloaded_mask.any():
        df.loc[offloaded_mask, "e2e_latency_ms"] += df.loc[offloaded_mask, "mec_latency_total_ms"]

    # End-to-end response time (from packet generation to final reception)
    df["e2e_response_time_ms"] = df["e2e_latency_ms"]

    # Check deadline misses with full e2e latency
    df["e2e_deadline_miss"] = (df["e2e_response_time_ms"] > df["deadline_ms"]).astype(int)

    return df


def print_summary(df, scheduler_type):
    """Print summary statistics"""
    print(f"\n{'='*70}")
    print(f"End-to-End Pipeline Summary ({scheduler_type.upper()} + Radio + MEC)")
    print(f"{'='*70}")

    print(f"\nPackets: {len(df)}")
    print(f"Vehicles: {df['vehicle_id'].nunique()}")

    print(f"\n--- CPU Layer (Scheduler: {scheduler_type.upper()}) ---")
    print(f"  Avg processing time: {df['processing_time_ms'].mean():.2f} ms")
    print(f"  Avg response time: {df['response_time_ms'].mean():.2f} ms")
    print(f"  CPU deadline misses: {df['deadline_miss'].sum()} ({df['deadline_miss'].mean()*100:.2f}%)")

    print(f"\n--- Radio Layer (V2X 5G NR) ---")
    print(f"  Avg radio latency: {df['radio_latency_total_ms'].mean():.2f} ms")
    print(f"  Max radio latency: {df['radio_latency_total_ms'].max():.2f} ms")
    print(f"  Avg transmission time: {df['radio_transmission_time_ms'].mean():.2f} ms")

    print(f"\n--- MEC Layer (Mobile Edge Computing) ---")
    offloaded = df[df["offload_to_mec"] == True]
    print(f"  Offloaded packets: {len(offloaded)} / {len(df)} ({len(offloaded)/len(df)*100:.1f}%)")

    if len(offloaded) > 0:
        print(f"  Avg MEC processing: {offloaded['mec_processing_time_ms'].mean():.2f} ms")
        print(f"  Avg MEC total latency: {offloaded['mec_latency_total_ms'].mean():.2f} ms")

    print(f"\n--- End-to-End Metrics ---")
    print(f"  Avg E2E latency: {df['e2e_latency_ms'].mean():.2f} ms")
    print(f"  Max E2E latency: {df['e2e_latency_ms'].max():.2f} ms")
    print(f"  P50 E2E latency: {df['e2e_latency_ms'].quantile(0.5):.2f} ms")
    print(f"  P95 E2E latency: {df['e2e_latency_ms'].quantile(0.95):.2f} ms")
    print(f"  P99 E2E latency: {df['e2e_latency_ms'].quantile(0.99):.2f} ms")
    print(f"  E2E deadline misses: {df['e2e_deadline_miss'].sum()} ({df['e2e_deadline_miss'].mean()*100:.2f}%)")

    print(f"\n--- Breakdown by Traffic Type ---")
    for traffic_type in sorted(df["traffic_type"].unique()):
        subset = df[df["traffic_type"] == traffic_type]
        offload_rate = (subset["offload_to_mec"].sum() / len(subset)) * 100 if len(subset) > 0 else 0
        print(f"  {traffic_type:10s}: {len(subset):5d} packets, "
              f"E2E avg={subset['e2e_latency_ms'].mean():6.2f} ms, "
              f"misses={subset['e2e_deadline_miss'].sum():4d} ({subset['e2e_deadline_miss'].mean()*100:5.2f}%), "
              f"offload={offload_rate:5.1f}%")

    print(f"\n{'='*70}")


def save_results(df, scheduler_type, output_dir="integration"):
    """Save integration results"""
    output_path = Path(__file__).parent.parent / output_dir
    output_path.mkdir(exist_ok=True)

    output_file = output_path / f"{scheduler_type}_radio_mec_e2e.csv"
    df.to_csv(output_file, index=False)
    print(f"\nResults saved to: {output_file}")


def main():
    """Run end-to-end integration demo"""
    print("NEURO-SLICE Step 6: Radio + MEC Integration Demo")
    print("="*70)

    # Choose scheduler (edf or aps)
    scheduler_type = "edf"  # Change to "aps" to test APS scheduler

    # Step 1: Load scheduled traffic
    df = load_scheduled_traffic(scheduler_type=scheduler_type)

    # Step 2: Add radio layer
    df, radio = add_radio_layer(df, link_capacity_mbps=100.0, propagation_delay_ms=2.0)

    # Step 3: Add MEC layer
    df, mec = add_mec_layer(df, processing_rate_ops_per_ms=5000.0)

    # Step 4: Calculate end-to-end metrics
    df = calculate_end_to_end_metrics(df)

    # Step 5: Print summary
    print_summary(df, scheduler_type)

    # Step 6: Save results
    save_results(df, scheduler_type)

    print("\n[OK] Integration complete!")


if __name__ == "__main__":
    main()
