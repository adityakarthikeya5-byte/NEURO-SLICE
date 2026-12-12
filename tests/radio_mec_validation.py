"""Validation tests for Radio and MEC models"""

import sys
import unittest
import pandas as pd
import numpy as np
from pathlib import Path

# Add parent directory to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent))

from radio.radio_model import V2XRadioModel, RadioChannel, RadioTransmissionModel
from mec.mec_model import MECOffloadingModel, MECServer, MECProcessingModel


class RadioModelTests(unittest.TestCase):
    """Test suite for V2X radio communication model"""

    def test_transmission_time_calculation(self):
        """Test that transmission time is calculated correctly"""
        channel = RadioChannel(
            capacity_bits_per_ms=100.0,  # 100 Mbps
            propagation_delay_ms=1.0
        )
        model = RadioTransmissionModel(channel)

        # 1000 bits at 100 bits/ms = 10ms
        tx_time = model.calculate_transmission_time(1000)
        self.assertGreaterEqual(tx_time, 10.0)
        # Should be rounded to slot boundaries
        self.assertAlmostEqual(tx_time % channel.slot_duration_ms, 0.0, places=6)

    def test_packet_transmission(self):
        """Test single packet transmission adds correct fields"""
        radio = V2XRadioModel(link_capacity_mbps=100.0, propagation_delay_ms=2.0)

        packet = {
            "packet_size_bits": 10000,
            "arrival_time_ms": 0.0
        }

        result = radio.tx_model.transmit_packet(packet, current_time_ms=0.0)

        # Check all required fields are added
        self.assertIn("radio_tx_start_ms", result)
        self.assertIn("radio_tx_finish_ms", result)
        self.assertIn("radio_latency_total_ms", result)
        self.assertIn("radio_propagation_delay_ms", result)

        # Latency should include transmission + propagation + processing
        self.assertGreater(result["radio_latency_total_ms"], 0.0)

    def test_propagation_delay(self):
        """Test that propagation delay is correctly applied"""
        radio = V2XRadioModel(link_capacity_mbps=1000.0, propagation_delay_ms=5.0)

        packet = {"packet_size_bits": 100, "arrival_time_ms": 0.0}
        result = radio.tx_model.transmit_packet(packet, current_time_ms=0.0)

        self.assertAlmostEqual(result["radio_propagation_delay_ms"], 5.0, places=2)

    def test_dataframe_integration(self):
        """Test processing multiple packets as DataFrame"""
        radio = V2XRadioModel(link_capacity_mbps=100.0)

        df = pd.DataFrame([
            {"packet_size_bits": 1000, "arrival_time_ms": 0.0},
            {"packet_size_bits": 2000, "arrival_time_ms": 5.0},
            {"packet_size_bits": 500, "arrival_time_ms": 10.0},
        ])

        result_df = radio.add_radio_latency(df)

        self.assertEqual(len(result_df), 3)
        self.assertTrue("radio_latency_total_ms" in result_df.columns)
        self.assertTrue(all(result_df["radio_latency_total_ms"] > 0))


class MECModelTests(unittest.TestCase):
    """Test suite for MEC offloading model"""

    def test_processing_time_calculation(self):
        """Test MEC processing time calculation"""
        server = MECServer(processing_rate_ops_per_ms=1000.0)
        model = MECProcessingModel(server)

        # 10000 ops at 1000 ops/ms = 10ms
        proc_time = model.calculate_processing_time(10000)
        self.assertAlmostEqual(proc_time, 10.0, places=2)

    def test_offloading_decision_safety_critical(self):
        """Test that safety-critical packets are NOT offloaded"""
        mec = MECOffloadingModel()

        # EBA (Emergency) should not be offloaded
        packet = {
            "traffic_type": "EBA",
            "computation_ops": 5000,
            "deadline_ms": 100.0
        }

        should_offload = mec.processing_model.should_offload(
            packet,
            current_queue_depth=10,
            radio_latency_ms=5.0
        )

        self.assertFalse(should_offload, "EBA packets should not be offloaded")

    def test_offloading_decision_heavy_computation(self):
        """Test that heavy computation packets are offloaded"""
        mec = MECOffloadingModel()

        # LiDAR (heavy computation) should be offloaded
        packet = {
            "traffic_type": "LiDAR",
            "computation_ops": 10000,
            "deadline_ms": 100.0
        }

        should_offload = mec.processing_model.should_offload(
            packet,
            current_queue_depth=10,
            radio_latency_ms=5.0
        )

        self.assertTrue(should_offload, "Heavy computation packets should be offloaded")

    def test_workload_assignment(self):
        """Test computation workload assignment to packets"""
        mec = MECOffloadingModel()

        df = pd.DataFrame([
            {"traffic_type": "EBA"},
            {"traffic_type": "LiDAR"},
            {"traffic_type": "CAM"},
        ])

        result_df = mec.add_computation_workload(df)

        self.assertTrue("computation_ops" in result_df.columns)
        self.assertTrue(all(result_df["computation_ops"] > 0))
        # LiDAR should have more ops than EBA
        self.assertGreater(
            result_df[result_df["traffic_type"] == "LiDAR"]["computation_ops"].iloc[0],
            result_df[result_df["traffic_type"] == "EBA"]["computation_ops"].iloc[0]
        )

    def test_packet_processing(self):
        """Test MEC packet processing adds correct fields"""
        mec = MECOffloadingModel(processing_rate_ops_per_ms=1000.0)

        packet = {
            "computation_ops": 5000,
            "mec_arrival_ms": 10.0,
            "deadline_ms": 100.0
        }

        result = mec.processing_model.process_packet(packet, arrival_time_ms=10.0)

        # Check required fields
        self.assertIn("mec_start_ms", result)
        self.assertIn("mec_finish_ms", result)
        self.assertIn("mec_processing_time_ms", result)
        self.assertIn("mec_latency_total_ms", result)

        # Processing time should match computation / rate
        expected_proc_time = 5000 / 1000.0
        self.assertAlmostEqual(result["mec_processing_time_ms"], expected_proc_time, places=2)

    def test_batch_processing_edf(self):
        """Test batch processing uses EDF ordering"""
        mec = MECOffloadingModel()

        packets = [
            {"mec_arrival_ms": 0.0, "absolute_deadline_ms": 50.0, "computation_ops": 1000},
            {"mec_arrival_ms": 0.0, "absolute_deadline_ms": 20.0, "computation_ops": 1000},
            {"mec_arrival_ms": 0.0, "absolute_deadline_ms": 100.0, "computation_ops": 1000},
        ]

        results = mec.processing_model.process_batch(packets, use_edf=True)

        # With EDF, packet with deadline 20ms should be processed first
        self.assertEqual(len(results), 3)
        # First processed packet should have earliest deadline
        finish_times = [p["mec_finish_ms"] for p in results]
        self.assertTrue(finish_times[0] < finish_times[1])  # Earlier deadline finishes first

    def test_dataframe_integration(self):
        """Test processing packets as DataFrame"""
        mec = MECOffloadingModel()

        df = pd.DataFrame([
            {"traffic_type": "LiDAR", "deadline_ms": 100, "arrival_time_ms": 0.0},
            {"traffic_type": "EBA", "deadline_ms": 3, "arrival_time_ms": 5.0},
        ])

        # Add workload
        df = mec.add_computation_workload(df)

        # Make offloading decisions
        df = mec.make_offloading_decisions(df, radio_latency_ms=5.0)

        self.assertTrue("offload_to_mec" in df.columns)
        self.assertTrue("computation_ops" in df.columns)


class IntegrationTests(unittest.TestCase):
    """Integration tests for Radio + MEC pipeline"""

    def test_end_to_end_pipeline(self):
        """Test full pipeline: Radio → MEC offloading → Processing"""
        # Create models
        radio = V2XRadioModel(link_capacity_mbps=100.0, propagation_delay_ms=2.0)
        mec = MECOffloadingModel(processing_rate_ops_per_ms=5000.0)

        # Create test packets with realistic deadlines for offloading
        df = pd.DataFrame([
            {"packet_size_bits": 10000, "traffic_type": "LiDAR", "deadline_ms": 200, "arrival_time_ms": 0.0},
            {"packet_size_bits": 1000, "traffic_type": "EBA", "deadline_ms": 3, "arrival_time_ms": 5.0},
            {"packet_size_bits": 5000, "traffic_type": "CAM", "deadline_ms": 100, "arrival_time_ms": 10.0},
        ])

        # Step 1: Add radio latency
        df = radio.add_radio_latency(df)
        self.assertTrue("radio_latency_total_ms" in df.columns)

        # Step 2: Add computation workload
        df = mec.add_computation_workload(df)
        self.assertTrue("computation_ops" in df.columns)

        # Step 3: Make offloading decisions
        avg_radio_latency = df["radio_latency_total_ms"].mean()
        df = mec.make_offloading_decisions(df, radio_latency_ms=avg_radio_latency)
        self.assertTrue("offload_to_mec" in df.columns)

        # EBA should not be offloaded
        eba_offloaded = df[df["traffic_type"] == "EBA"]["offload_to_mec"].iloc[0]
        self.assertFalse(eba_offloaded, "EBA should not be offloaded")

        # LiDAR should likely be offloaded (heavy computation, long deadline)
        lidar_offloaded = df[df["traffic_type"] == "LiDAR"]["offload_to_mec"].iloc[0]
        self.assertTrue(lidar_offloaded, "LiDAR with long deadline should be offloaded")

    def test_statistics_reporting(self):
        """Test that statistics are correctly reported"""
        radio = V2XRadioModel(link_capacity_mbps=100.0)
        mec = MECOffloadingModel()

        df = pd.DataFrame([
            {"packet_size_bits": 1000, "traffic_type": "CAM", "deadline_ms": 50, "arrival_time_ms": 0.0}
            for i in range(10)
        ])

        # Process through pipeline
        df = radio.add_radio_latency(df)
        df = mec.add_computation_workload(df)
        df = mec.make_offloading_decisions(df, radio_latency_ms=5.0)

        # Get statistics
        radio_stats = radio.get_statistics()
        mec_stats = mec.get_statistics()

        self.assertIn("packets_transmitted", radio_stats)
        self.assertEqual(radio_stats["packets_transmitted"], 10)


if __name__ == "__main__":
    runner = unittest.TextTestRunner(verbosity=2)

    # Run all test suites
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()

    suite.addTests(loader.loadTestsFromTestCase(RadioModelTests))
    suite.addTests(loader.loadTestsFromTestCase(MECModelTests))
    suite.addTests(loader.loadTestsFromTestCase(IntegrationTests))

    result = runner.run(suite)

    # Print summary
    print(f"\n{'='*70}")
    print(f"Radio & MEC Model Tests: {result.testsRun} total")
    print(f"✅ Passed: {result.testsRun - len(result.failures) - len(result.errors)}")
    print(f"❌ Failed: {len(result.failures) + len(result.errors)}")
    print(f"{'='*70}")

    sys.exit(not result.wasSuccessful())
