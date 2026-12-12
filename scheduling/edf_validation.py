"""Standalone validation for the non-preemptive EDF baseline."""
import sys
import unittest
import pandas as pd

try:
    import matplotlib.pyplot  # noqa: F401
except ModuleNotFoundError:
    import types
    matplotlib = types.ModuleType("matplotlib")
    pyplot = types.ModuleType("matplotlib.pyplot")
    matplotlib.pyplot = pyplot
    sys.modules["matplotlib"] = matplotlib
    sys.modules["matplotlib.pyplot"] = pyplot
from edf_scheduler import calculate_absolute_deadlines, schedule_vehicle_edf, process_all_vehicles, load_traffic_dataset

TOL = 1e-9

def packets(rows):
    df = pd.DataFrame(rows)
    for column, value in {"vehicle_id":"vehicle_test", "traffic_type":"TEST", "event_type":"normal", "event_id":pd.NA, "priority":1}.items():
        if column not in df:
            df[column] = value
    return calculate_absolute_deadlines(df)

class EDFTests(unittest.TestCase):
    def test_basic_edf_ordering(self):
        out = schedule_vehicle_edf(packets([
            {"packet_id":"late","timestamp":0,"deadline_ms":20,"packet_size_bits":1000},
            {"packet_id":"early","timestamp":0,"deadline_ms":5,"packet_size_bits":1000},
            {"packet_id":"middle","timestamp":0,"deadline_ms":10,"packet_size_bits":1000},
        ]))
        self.assertEqual(out.packet_id.tolist(), ["early", "middle", "late"])

    def test_arrival_time_constraint(self):
        out = schedule_vehicle_edf(packets([
            {"packet_id":"available","timestamp":0,"deadline_ms":100,"packet_size_bits":10000},
            {"packet_id":"future","timestamp":5,"deadline_ms":1,"packet_size_bits":1000},
        ])).set_index("packet_id")
        self.assertEqual(out.index.tolist(), ["available", "future"])
        self.assertGreaterEqual(out.loc["future", "processing_start_ms"], 5)

    def test_non_preemptive_execution(self):
        out = schedule_vehicle_edf(packets([
            {"packet_id":"long","timestamp":0,"deadline_ms":100,"packet_size_bits":100000},
            {"packet_id":"safety","timestamp":1,"deadline_ms":3,"packet_size_bits":1000,"priority":5},
        ])).set_index("packet_id")
        self.assertAlmostEqual(out.loc["long", "processing_finish_ms"], 10)
        self.assertAlmostEqual(out.loc["safety", "processing_start_ms"], 10)

    def test_idle_cpu_behavior(self):
        out = schedule_vehicle_edf(packets([
            {"packet_id":"first","timestamp":0,"deadline_ms":20,"packet_size_bits":1000},
            {"packet_id":"later","timestamp":20,"deadline_ms":20,"packet_size_bits":1000},
        ])).set_index("packet_id")
        self.assertAlmostEqual(out.loc["later", "processing_start_ms"], 20)
        self.assertAlmostEqual(out.loc["later", "queueing_time_ms"], 0)

    def test_absolute_deadline_calculation(self):
        out = calculate_absolute_deadlines(pd.DataFrame({"timestamp":[0,15.5,100],"deadline_ms":[3,20,500]}))
        self.assertEqual(out.absolute_deadline_ms.tolist(), [3,35.5,600])

    def test_deadline_miss_calculation(self):
        out = schedule_vehicle_edf(packets([
            {"packet_id":"on_time","timestamp":0,"deadline_ms":1,"packet_size_bits":10000},
            {"packet_id":"late","timestamp":1,"deadline_ms":0.5,"packet_size_bits":10000},
        ])).set_index("packet_id")
        self.assertEqual(out.loc["on_time", "deadline_miss"], 0)
        self.assertEqual(out.loc["late", "deadline_miss"], 1)

    def test_every_packet_processed_once(self):
        source = packets([{"packet_id":f"p{i}","timestamp":i,"deadline_ms":20,"packet_size_bits":1000} for i in range(4)])
        out = schedule_vehicle_edf(source)
        self.assertEqual(len(out), len(source))
        self.assertTrue(out.packet_id.is_unique)
        self.assertEqual(set(out.packet_id), set(source.packet_id))

    def test_edf_tie_breaking(self):
        out = schedule_vehicle_edf(packets([
            {"packet_id":"running","timestamp":0,"deadline_ms":100,"packet_size_bits":50000},
            {"packet_id":"earlier","timestamp":1,"deadline_ms":14,"packet_size_bits":1000,"priority":1},
            {"packet_id":"higher","timestamp":2,"deadline_ms":13,"packet_size_bits":1000,"priority":5},
            {"packet_id":"first","timestamp":2,"deadline_ms":13,"packet_size_bits":1000,"priority":1},
            {"packet_id":"second","timestamp":2,"deadline_ms":13,"packet_size_bits":1000,"priority":1},
        ]))
        self.assertEqual(out.packet_id.tolist(), ["running","earlier","higher","first","second"])

def real_checks():
    source = load_traffic_dataset().copy()
    source["_validation_id"] = range(len(source))
    out = process_all_vehicles(source)
    checks = []
    def add(name, condition): checks.append((name, bool(condition)))
    add("Every packet has processing start and finish times", out.processing_start_ms.notna().all() and out.processing_finish_ms.notna().all())
    add("No packet starts before arrival", (out.processing_start_ms >= out.arrival_time_ms-TOL).all())
    add("Processing finish is after start", (out.processing_finish_ms >= out.processing_start_ms-TOL).all())
    add("Processing duration is correct", ((out.processing_finish_ms-out.processing_start_ms-out.processing_time_ms).abs() <= TOL).all())
    add("Absolute deadlines are correct", ((out.absolute_deadline_ms-out.arrival_time_ms-out.deadline_ms).abs() <= TOL).all())
    add("Queueing times are correct", ((out.queueing_time_ms-(out.processing_start_ms-out.arrival_time_ms)).abs() <= TOL).all())
    add("Response times are correct", ((out.response_time_ms-(out.processing_finish_ms-out.arrival_time_ms)).abs() <= TOL).all())
    add("Deadline miss flags are correct", out.deadline_miss.eq((out.processing_finish_ms > out.absolute_deadline_ms).astype(int)).all())
    add("Each input packet is processed exactly once", len(source)==len(out) and out._validation_id.is_unique and set(source._validation_id)==set(out._validation_id))
    no_overlap = True; edf_trace = True
    for _, trace in out.groupby("vehicle_id"):
        trace = trace.sort_values("processing_start_ms", kind="stable")
        starts, finishes = trace.processing_start_ms.to_numpy(), trace.processing_finish_ms.to_numpy()
        no_overlap &= (starts[1:] >= finishes[:-1]-TOL).all()
        remaining = {r["_validation_id"]:r for r in trace.to_dict("records")}
        for row in trace.to_dict("records"):
            eligible = [r for r in remaining.values() if r["arrival_time_ms"] <= row["processing_start_ms"]+TOL]
            expected = min(eligible, key=lambda r:(r["absolute_deadline_ms"],r["arrival_time_ms"],-r["priority"],r["_validation_id"]))
            edf_trace &= expected["_validation_id"] == row["_validation_id"]
            del remaining[row["_validation_id"]]
    add("Independent vehicle CPUs have no overlapping packets", no_overlap)
    add("Ready-queue EDF trace selects eligible earliest deadline", edf_trace)
    return checks, len(source), len(out)

def main():
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(EDFTests)
    result = unittest.TextTestRunner(verbosity=0).run(suite)
    names = ["Basic EDF ordering","Arrival-time constraint","Non-preemptive execution","Idle CPU behavior","Absolute deadline calculation","Deadline-miss calculation","Every packet processed exactly once","EDF tie-breaking"]
    print("NEURO-SLICE Step 4A: EDF Validation")
    for name in names: print(f"[PASS] {name}" if result.wasSuccessful() else f"[FAIL] {name} (see unittest output)")
    checks, inputs, outputs = real_checks()
    for name, passed in checks: print(f"[{'PASS' if passed else 'FAIL'}] {name}")
    sp = 8-result.testsRun+result.testsRun-result.failures.__len__()-result.errors.__len__()
    rp = sum(p for _,p in checks)
    print(f"\nSynthetic tests: {result.testsRun-result.failures.__len__()-result.errors.__len__()} passed, {len(result.failures)+len(result.errors)} failed")
    print(f"Real-dataset invariants: {rp} passed, {len(checks)-rp} failed")
    print(f"Input packet count: {inputs}")
    print(f"Output packet count: {outputs}")
    ok = result.wasSuccessful() and rp == len(checks)
    print("Scheduler bugs discovered: none" if ok else "Scheduler bugs discovered: inspect failed checks above")
    print("Result: ALL TESTS PASSED" if ok else "Result: VALIDATION FAILED")
    return 0 if ok else 1

if __name__ == "__main__":
    sys.exit(main())


