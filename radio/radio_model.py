"""V2X Radio Communication Model for 5G NR (New Radio)

This module simulates V2X (Vehicle-to-Everything) communication delays including:
- Transmission time (packet size / link capacity)
- Air interface queueing (PHY layer queue)
- Scheduling latency (resource allocation)
- Propagation delay (distance-based)

5G NR Parameters (Realistic):
- Link capacity: 100-1000 Mbps (depending on distance, channel quality)
- Latency budget: 1-10ms (3GPP URLLC targets)
- Scheduling granularity: 0.125ms (1 slot in FR1)
"""

import numpy as np
from dataclasses import dataclass
from typing import List, Tuple, Optional
import pandas as pd


@dataclass
class RadioChannel:
    """Represents a V2X radio channel with realistic 5G NR parameters"""
    # Link capacity in bits per millisecond (Mbps / 1000)
    capacity_bits_per_ms: float
    # Propagation delay based on distance (in milliseconds)
    propagation_delay_ms: float
    # Queue size (in packets) - models limited PHY layer buffering
    queue_size_packets: int = 100
    # Processing delay per packet (scheduler, encoding)
    processing_delay_ms: float = 0.5
    # Scheduling slot duration (1 slot = 0.125ms in 5G FR1)
    slot_duration_ms: float = 0.125


class RadioTransmissionModel:
    """Simulates V2X packet transmission through 5G NR radio link"""

    def __init__(self, channel: RadioChannel):
        self.channel = channel
        self.tx_queue = []  # Queue of packets awaiting transmission
        self.last_slot_time_ms = 0.0
        self.total_transmitted = 0

    def calculate_transmission_time(self, packet_size_bits: int) -> float:
        """Calculate transmission time for a packet (in milliseconds)

        Args:
            packet_size_bits: Size of packet in bits

        Returns:
            Transmission time in milliseconds
        """
        transmission_time = packet_size_bits / self.channel.capacity_bits_per_ms
        # Round up to nearest scheduling slot
        num_slots = int(np.ceil(transmission_time / self.channel.slot_duration_ms))
        return num_slots * self.channel.slot_duration_ms

    def transmit_packet(
        self,
        packet: dict,
        current_time_ms: float,
        source_distance_m: float = 100.0
    ) -> dict:
        """Simulate transmission of a single packet through radio link

        Args:
            packet: Packet dict with at minimum 'packet_size_bits'
            current_time_ms: Current simulation time
            source_distance_m: Distance from transmitter to receiver (affects propagation)

        Returns:
            Updated packet dict with radio timing fields added
        """
        # Calculate distances and delays
        propagation_delay = self.channel.propagation_delay_ms
        transmission_time = self.calculate_transmission_time(packet["packet_size_bits"])
        processing_delay = self.channel.processing_delay_ms

        # Estimate when packet can start transmitting (after PHY queue)
        # In a real system, this would be based on scheduling decisions
        tx_start_time = current_time_ms + processing_delay

        # Packet transmission period
        tx_finish_time = tx_start_time + transmission_time

        # Packet arrives at receiver after propagation delay
        rx_arrival_time = tx_finish_time + propagation_delay

        # Total radio latency (from input to PHY queue to receiver)
        radio_latency = rx_arrival_time - current_time_ms

        # Update packet with radio timing
        packet.update({
            "radio_tx_start_ms": tx_start_time,
            "radio_tx_finish_ms": tx_finish_time,
            "radio_transmission_time_ms": transmission_time,
            "radio_propagation_delay_ms": propagation_delay,
            "radio_processing_delay_ms": processing_delay,
            "radio_rx_arrival_ms": rx_arrival_time,
            "radio_latency_total_ms": radio_latency,
        })

        self.total_transmitted += 1
        return packet

    def transmit_batch(
        self,
        packets: List[dict],
        current_time_ms: float,
        congestion_factor: float = 1.0
    ) -> List[dict]:
        """Transmit multiple packets with congestion modeling

        Args:
            packets: List of packet dicts
            current_time_ms: Current simulation time
            congestion_factor: Multiplier for processing delay (1.0 = no congestion)

        Returns:
            List of updated packets with radio timing
        """
        results = []
        queue_delay = 0.0

        for packet in packets:
            # Apply congestion by increasing processing delay
            original_processing = self.channel.processing_delay_ms
            self.channel.processing_delay_ms *= congestion_factor

            # Transmit with accumulated queue delay
            tx_packet = self.transmit_packet(packet, current_time_ms + queue_delay)
            results.append(tx_packet)

            # Update queue delay for next packet
            queue_delay += self.channel.processing_delay_ms

            # Restore original processing delay
            self.channel.processing_delay_ms = original_processing

        return results


class V2XRadioModel:
    """High-level V2X communication model for simulation integration"""

    def __init__(
        self,
        link_capacity_mbps: float = 100.0,
        propagation_delay_ms: float = 2.0,
        channel_quality_factor: float = 1.0
    ):
        """Initialize V2X radio model

        Args:
            link_capacity_mbps: Link capacity in Mbps (100-1000 typical for 5G)
            propagation_delay_ms: Propagation delay in ms (depends on distance)
            channel_quality_factor: Multiplier for capacity degradation (0.5-1.0)
        """
        # Convert Mbps to bits/ms: 1 Mbps = 1,000,000 bits/sec = 1,000 bits/ms
        effective_capacity = (link_capacity_mbps * 1000.0) * channel_quality_factor

        self.channel = RadioChannel(
            capacity_bits_per_ms=effective_capacity,
            propagation_delay_ms=propagation_delay_ms,
            processing_delay_ms=0.5  # 5G slot = 0.125ms, minimum 1 slot latency
        )
        self.tx_model = RadioTransmissionModel(self.channel)

    def add_radio_latency(
        self,
        packets_df: pd.DataFrame,
        congestion_level: float = 1.0
    ) -> pd.DataFrame:
        """Add radio latency to all packets in a dataframe

        Args:
            packets_df: DataFrame with packets (must have 'packet_size_bits')
            congestion_level: Congestion factor (1.0 = baseline, >1.0 = congested)

        Returns:
            DataFrame with radio timing columns added
        """
        result_rows = []

        for idx, packet in packets_df.iterrows():
            packet_dict = packet.to_dict()
            # Transmit with current time based on packet arrival
            current_time = packet_dict.get("arrival_time_ms", idx * 0.1)

            tx_packet = self.tx_model.transmit_packet(
                packet_dict,
                current_time_ms=current_time
            )
            result_rows.append(tx_packet)

        result_df = pd.DataFrame(result_rows)
        return result_df

    def get_statistics(self) -> dict:
        """Return statistics about radio transmission"""
        return {
            "packets_transmitted": self.tx_model.total_transmitted,
            "link_capacity_mbps": self.channel.capacity_bits_per_ms * 1000,
            "propagation_delay_ms": self.channel.propagation_delay_ms,
            "avg_processing_delay_ms": self.channel.processing_delay_ms,
        }
