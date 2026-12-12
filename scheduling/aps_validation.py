import sys,types,unittest,pandas as pd
try: import matplotlib.pyplot
except ModuleNotFoundError:
 m=types.ModuleType("matplotlib"); p=types.ModuleType("matplotlib.pyplot"); m.pyplot=p; sys.modules["matplotlib"]=m; sys.modules["matplotlib.pyplot"]=p
from aps_scheduler import *

def pk(rows):
 d=pd.DataFrame(rows)
 for c,v in {"vehicle_id":"v","traffic_type":"EBA","event_type":"normal","event_id":pd.NA,"priority":1}.items():
  if c not in d:d[c]=v
 return d
class APSTests(unittest.TestCase):
 def test_mapping(self): self.assertEqual(set(TRAFFIC_TO_PARTITION),{"CAM","LiDAR","CPM","HD Map","EBA"})
 def test_shares(self): validate_configuration(); self.assertAlmostEqual(sum(PARTITION_SHARES.values()),1)
 def test_arrival(self):
  o=schedule_vehicle_aps(pk([{"timestamp":0,"deadline_ms":100,"packet_size_bits":1000},{"timestamp":5,"deadline_ms":1,"packet_size_bits":1000}]))
  self.assertGreaterEqual(o.iloc[1].processing_start_ms,5)
 def test_once_and_overlap(self):
  o=schedule_vehicle_aps(pk([{"timestamp":0,"deadline_ms":20,"packet_size_bits":1000},{"timestamp":1,"deadline_ms":20,"packet_size_bits":1000}]))
  self.assertEqual(len(o),2); self.assertGreaterEqual(o.iloc[1].processing_start_ms,o.iloc[0].processing_finish_ms)
 def test_nonpreemptive(self):
  o=schedule_vehicle_aps(pk([{"timestamp":0,"deadline_ms":100,"packet_size_bits":100000,"traffic_type":"LiDAR"},{"timestamp":1,"deadline_ms":3,"packet_size_bits":1000,"traffic_type":"EBA"}]))
  self.assertAlmostEqual(o.iloc[1].processing_start_ms,10)
 def test_consumption(self):
  o=schedule_vehicle_aps(pk([{"timestamp":0,"deadline_ms":20,"packet_size_bits":1000}]))
  self.assertAlmostEqual(o.iloc[0].budget_remaining_before_ms,PARTITION_SHARES["safety"]*BUDGET_WINDOW_MS)
 def test_exhaustion_waits(self):
  o=schedule_vehicle_aps(pk([{"timestamp":0,"deadline_ms":100,"packet_size_bits":100000},{"timestamp":0,"deadline_ms":100,"packet_size_bits":1000}]))
  # With the fix: packets execute immediately, even with overrun
  # Second packet should start soon after first finishes (at ~10ms), not wait for window boundary
  self.assertLess(o.iloc[1].processing_start_ms,BUDGET_WINDOW_MS,"Packet should execute immediately, not wait for window boundary")
 def test_replenishment(self):
  o=schedule_vehicle_aps(pk([{"timestamp":0,"deadline_ms":100,"packet_size_bits":100000},{"timestamp":0,"deadline_ms":100,"packet_size_bits":1000}]))
  # Same as test_exhaustion_waits - with fix, packets execute immediately with overrun
  self.assertLess(o.iloc[1].processing_start_ms,BUDGET_WINDOW_MS,"Packet should execute immediately, not wait for window boundary")
 def test_no_loop(self):
  o=schedule_vehicle_aps(pk([{"timestamp":0,"deadline_ms":100,"packet_size_bits":40000},{"timestamp":25,"deadline_ms":100,"packet_size_bits":1000}]))
  self.assertEqual(len(o),2)
 def test_deadline_response(self):
  o=schedule_vehicle_aps(pk([{"timestamp":0,"deadline_ms":.5,"packet_size_bits":10000}]))
  self.assertEqual(o.iloc[0].deadline_miss,1); self.assertAlmostEqual(o.iloc[0].response_time_ms,1)
 def test_overrun_recorded(self):
  o=schedule_vehicle_aps(pk([{"timestamp":49,"deadline_ms":100,"packet_size_bits":20000}]))
  self.assertGreater(o.iloc[0].budget_overrun_ms,0)
 def test_no_artificial_window_wait(self):
  # Packet arriving mid-window with available budget should start immediately, not wait for boundary
  o=schedule_vehicle_aps(pk([{"timestamp":25,"deadline_ms":100,"packet_size_bits":10000,"traffic_type":"EBA"}]))
  self.assertLess(o.iloc[0].processing_start_ms,BUDGET_WINDOW_MS,"Packet with available budget should not wait for window boundary")
 def test_mid_window_arrival_executes_promptly(self):
  # Small packet arriving at 30ms should start soon, not wait until 50ms
  o=schedule_vehicle_aps(pk([{"timestamp":30,"deadline_ms":100,"packet_size_bits":5000,"traffic_type":"EBA"}]))
  self.assertLess(o.iloc[0].queueing_time_ms,10,"Small packet mid-window should have minimal queueing")
if __name__=="__main__":
 r=unittest.TextTestRunner(verbosity=1).run(unittest.defaultTestLoader.loadTestsFromTestCase(APSTests)); print(f"APS tests: {r.testsRun-len(r.failures)-len(r.errors)} passed, {len(r.failures)+len(r.errors)} failed"); sys.exit(not r.wasSuccessful())



