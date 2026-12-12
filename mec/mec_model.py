"""Mobile Edge Computing (MEC) Model for V2X Offloading

This module simulates MEC server processing for V2X packets including:
- MEC server queueing (FCFS or priority-based)
- Processing time (computation workload)
- Offloading decisions (local vs edge)
- Return path latency (MEC back to vehicle)

MEC Parameters (Realistic):
- Processing capacity: 1000-10000 operations/ms (much faster than vehicle ECU)
- Queue depth: 500 packets (typical edge server)
- Offloading overhead: 1-2ms (decision + setup)
"""

import numpy as np
from dataclasses import dataclass
from typing import List, Dict, Optional
import pandas as pd
import heapq


@dataclass
class MECServer:
    """Represents a Mobile Edge Computing server"""
    # Processing capacity in operations per millisecond
    processing_rate_ops_per_ms: float
    # Maximum queue depth (packets)
    max_queue_depth: int = 500
    # Offloading decision overhead (ms)
    offloading_overhead_ms: float = 1.5
    # Return path latency (MEC to vehicle)
    return_path_latency_ms: float = 2.0


class MECProcessingModel:
    """Simulates MEC server packet processing"""

    def __init__(self, server: MECServer):
        self.server = server
        self.queue = []  # Priority queue (deadline, arrival, packet)
        self.total_processed = 0
        self.total_offloaded = 0
        self.total_local = 0
        self.queue_overflow_count = 0

    def calculate_processing_time(self, computation_ops: int) -> float:
        """Calculate processing time for a computational workload

        Args:
            computation_ops: Number of operations required

        Returns:
            Processing time in milliseconds
        """
        return computation_ops / self.server.processing_rate_ops_per_ms

    def should_offload(
        self,
        packet: dict,
        current_queue_depth: int,
        radio_latency_ms: float
    ) -> bool:
        """Decide whether to offload packet to MEC or process locally

        Simple heuristic:
        - Offload if MEC queue not too deep
        - Offload if deadline allows for radio + MEC + return latency
        - Don't offload safety-critical packets (too risky)

        Args:
            packet: Packet dict
            current_queue_depth: Current MEC queue depth
            radio_latency_ms: Expected radio transmission latency

        Returns:
            True if should offload, False if process locally
        """
        # Safety-critical packets should not be offloaded (too risky)
        if packet.get("traffic_type") == "EBA":
            return False

        # Check if queue has capacity (more lenient)
        if current_queue_depth >= self.server.max_queue_depth:
            return False  # Queue full

        # Estimate total MEC latency
        estimated_processing = self.calculate_processing_time(
            packet.get("computation_ops", 1000)
        )
        total_mec_latency = (
            radio_latency_ms +
            self.server.offloading_overhead_ms +
            estimated_processing +
            self.server.return_path_latency_ms
        )

        # Check if deadline allows offloading
        deadline_slack = packet.get("deadline_ms", 100) - total_mec_latency
        if deadline_slack < 1.0:  # Need at least 1ms slack
            return False

        # Offload computation-heavy packets (LiDAR > 8000 ops, CPM > 7000 ops)
        computation_ops = packet.get("computation_ops", 0)
        if computation_ops > 7000:
            return True

        # Default: process locally for simple packets
        return False

    def process_packet(
        self,
        packet: dict,
        arrival_time_ms: float,
        is_offloaded: bool = True
    ) -> dict:
        """Process a packet on MEC server

        Args:
            packet: Packet dict
            arrival_time_ms: When packet arrives at MEC
            is_offloaded: Whether packet was offloaded (vs already at MEC)

        Returns:
            Updated packet with MEC processing fields
        """
        # Calculate processing time
        computation_ops = packet.get("computation_ops", 1000)
        processing_time = self.calculate_processing_time(computation_ops)

        # MEC processing start and finish
        mec_start_time = arrival_time_ms
        if is_offloaded:
            mec_start_time += self.server.offloading_overhead_ms

        mec_finish_time = mec_start_time + processing_time

        # Return path (back to vehicle)
        return_arrival_time = mec_finish_time + self.server.return_path_latency_ms

        # Total MEC latency (from arrival at MEC to return to vehicle)
        mec_latency_total = return_arrival_time - arrival_time_ms

        # Update packet
        packet.update({
            "mec_arrival_ms": arrival_time_ms,
            "mec_start_ms": mec_start_time,
            "mec_finish_ms": mec_finish_time,
            "mec_processing_time_ms": processing_time,
            "mec_return_arrival_ms": return_arrival_time,
            "mec_latency_total_ms": mec_latency_total,
            "mec_offloading_overhead_ms": self.server.offloading_overhead_ms if is_offloaded else 0.0,
            "computation_ops": computation_ops,
        })

        self.total_processed += 1
        if is_offloaded:
            self.total_offloaded += 1
        else:
            self.total_local += 1

        return packet

    def process_batch(
        self,
        packets: List[dict],
        use_edf: bool = True
    ) -> List[dict]:
        """Process multiple packets with queueing

        Args:
            packets: List of packet dicts
            use_edf: If True, process by deadline (EDF), else FCFS

        Returns:
            List of processed packets
        """
        results = []
        current_time = 0.0

        # Sort packets
        if use_edf:
            packets_sorted = sorted(
                packets,
                key=lambda p: (
                    p.get("absolute_deadline_ms", float("inf")),
                    p.get("mec_arrival_ms", 0.0)
                )
            )
        else:
            packets_sorted = sorted(packets, key=lambda p: p.get("mec_arrival_ms", 0.0))

        for packet in packets_sorted:
            arrival = packet.get("mec_arrival_ms", 0.0)
            # MEC server processes packets serially
            start_time = max(current_time, arrival)

            # Update packet arrival to actual processing start
            packet["mec_arrival_ms"] = arrival
            processed = self.process_packet(packet, start_time, is_offloaded=True)

            # Update current time to when this packet finishes
            current_time = processed["mec_finish_ms"]

            results.append(processed)

        return results


class MECOffloadingModel:
    """High-level MEC offloading model for simulation integration"""

    def __init__(
        self,
        processing_rate_ops_per_ms: float = 5000.0,
        offloading_overhead_ms: float = 1.5,
        return_path_latency_ms: float = 2.0
    ):
        """Initialize MEC offloading model

        Args:
            processing_rate_ops_per_ms: MEC processing capacity (ops/ms)
            offloading_overhead_ms: Overhead for offloading decision
            return_path_latency_ms: Return path latency (MEC to vehicle)
        """
        self.server = MECServer(
            processing_rate_ops_per_ms=processing_rate_ops_per_ms,
            offloading_overhead_ms=offloading_overhead_ms,
            return_path_latency_ms=return_path_latency_ms
        )
        self.processing_model = MECProcessingModel(self.server)

    def add_computation_workload(
        self,
        packets_df: pd.DataFrame,
        workload_map: Optional[Dict[str, int]] = None
    ) -> pd.DataFrame:
        """Assign computation workload to packets based on traffic type

        Args:
            packets_df: DataFrame with packets
            workload_map: Dict mapping traffic_type to computation ops

        Returns:
            DataFrame with 'computation_ops' column added
        """
        if workload_map is None:
            # Default workload mapping
            workload_map = {
                "EBA": 500,        # Emergency: simple processing
                "CAM": 2000,       # Cooperative awareness: moderate
                "LiDAR": 10000,    # LiDAR: heavy (point cloud processing)
                "CPM": 8000,       # Collective perception: heavy
                "HD Map": 5000,    # HD Map: moderate-heavy
            }

        packets_df = packets_df.assign(
            computation_ops=packets_df["traffic_type"].map(workload_map).fillna(1000)
        )
        return packets_df

    def make_offloading_decisions(
        self,
        packets_df: pd.DataFrame,
        radio_latency_ms: float = 5.0
    ) -> pd.DataFrame:
        """Decide which packets to offload to MEC

        Args:
            packets_df: DataFrame with packets (must have computation_ops, deadline_ms)
            radio_latency_ms: Expected radio latency for offloading

        Returns:
            DataFrame with 'offload_to_mec' column added (True/False)
        """
        offload_decisions = []

        for idx, packet in packets_df.iterrows():
            packet_dict = packet.to_dict()
            current_queue_depth = len(self.processing_model.queue)

            should_offload = self.processing_model.should_offload(
                packet_dict,
                current_queue_depth,
                radio_latency_ms
            )
            offload_decisions.append(should_offload)

        packets_df["offload_to_mec"] = offload_decisions
        return packets_df

    def process_offloaded_packets(
        self,
        packets_df: pd.DataFrame,
        use_edf: bool = True
    ) -> pd.DataFrame:
        """Process packets that were offloaded to MEC

        Args:
            packets_df: DataFrame with packets (must have 'offload_to_mec')
            use_edf: Use EDF scheduling at MEC

        Returns:
            DataFrame with MEC processing fields added
        """
        # Separate offloaded vs local packets
        offloaded = packets_df[packets_df["offload_to_mec"] == True].copy()
        local = packets_df[packets_df["offload_to_mec"] == False].copy()

        if len(offloaded) > 0:
            # Process offloaded packets through MEC
            offloaded_list = offloaded.to_dict("records")
            processed_list = self.processing_model.process_batch(offloaded_list, use_edf=use_edf)
            processed_df = pd.DataFrame(processed_list)

            # Merge back with local packets
            result_df = pd.concat([processed_df, local], ignore_index=True)
        else:
            result_df = packets_df.copy()

        return result_df

    def get_statistics(self) -> dict:
        """Return statistics about MEC processing"""
        return {
            "packets_processed": self.processing_model.total_processed,
            "packets_offloaded": self.processing_model.total_offloaded,
            "packets_local": self.processing_model.total_local,
            "offload_rate": (
                self.processing_model.total_offloaded / max(1, self.processing_model.total_processed)
            ),
            "processing_rate_ops_per_ms": self.server.processing_rate_ops_per_ms,
            "queue_overflows": self.processing_model.queue_overflow_count,
        }
