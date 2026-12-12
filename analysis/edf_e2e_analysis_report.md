# End-to-End Latency Analysis Report

**Scheduler:** EDF
**Analysis Date:** 2026-12-06
**Total Packets:** 15,421
**Total Vehicles:** 100

---

## Executive Summary

### Latency Performance

| Metric | Value |
|--------|-------|
| **Mean Latency** | 12.26 ms |
| **Median Latency** | 18.60 ms |
| **P95 Latency** | 18.60 ms |
| **P99 Latency** | 18.60 ms |
| **Max Latency** | 18.60 ms |
| **Std Dev** | 6.79 ms |

### Deadline Performance

| Metric | Value |
|--------|-------|
| **Packets Meeting Deadline** | 15,421 (100.00%) |
| **Packets Missing Deadline** | 0 (0.00%) |
| **Overall Miss Rate** | 0.00% |

### Verdict: ✅ PASS

---

## Latency Component Breakdown

Average contribution of each layer:

| Component | Avg Latency (ms) | % of Total |
|-----------|-----------------|-----------|
| CPU Processing | 5.93 | 48.3% |
| Radio Transmission | 0.65 | 5.3% |
| Radio Propagation | 2.00 | 16.3% |
| Radio Processing | 0.50 | 4.1% |
| MEC Overhead | 1.50 | 12.2% |
| MEC Processing | 1.96 | 15.9% |
| MEC Return Path | 2.00 | 16.3% |

---

## Per-Traffic-Type Analysis

| Traffic Type | Packets | Avg Latency (ms) | P95 (ms) | P99 (ms) | Miss Rate | Offload Rate |
|--------------|---------|------------------|----------|----------|-----------|--------------|
| CAM | 6000 | 4.35 | 4.35 | 4.35 | 0.00% | 0.0% |
| CPM | 1000 | 8.92 | 8.93 | 8.93 | 0.00% | 100.0% |
| EBA | 21 | 2.83 | 2.83 | 2.83 | 0.00% | 0.0% |
| HD Map | 400 | 13.10 | 13.10 | 13.10 | 0.00% | 0.0% |
| LiDAR | 8000 | 18.60 | 18.60 | 18.60 | 0.00% | 100.0% |


### Key Findings by Traffic Type:

- **CAM**: 4.35 ms avg, 0.00% misses, 0.0% offloaded
- **CPM**: 8.92 ms avg, 0.00% misses, 100.0% offloaded
- **EBA**: 2.83 ms avg, 0.00% misses, 0.0% offloaded
- **HD Map**: 13.10 ms avg, 0.00% misses, 0.0% offloaded
- **LiDAR**: 18.60 ms avg, 0.00% misses, 100.0% offloaded

---

## Emergency Traffic Analysis (EBA/Safety-Critical)

- **total_eba_packets**: 21
- **avg_latency_ms**: 2.83
- **max_latency_ms**: 2.83
- **avg_deadline_ms**: 3.00
- **max_deadline_ms**: 3.00
- **min_deadline_ms**: 3.00
- **deadline_miss_count**: 0
- **deadline_miss_rate**: 0.00
- **avg_slack_ms**: 0.17
- **min_slack_ms**: 0.17
- **safety_verdict**: PASS - All EBA packets meet deadlines


### Safety Verdict: PASS - All EBA packets meet deadlines

---

## Offloading Impact Analysis

| Metric | Value |
|--------|-------|
| **Offload Rate** | 58.4% |
| **Offloaded Packets** | 9,000 |
| **Local Packets** | 6,421 |

### Latency Comparison

| Metric | Offloaded | Local | Difference |
|--------|-----------|-------|------------|
| **Avg Latency (ms)** | 17.52 | 4.89 | 12.63 |
| **P95 Latency (ms)** | 18.60 | 13.10 | - |
| **Miss Rate** | 0.00% | 0.00% | - |

---

## Per-Vehicle Latency Distribution

Top 10 vehicles by worst-case latency:

- **vehicle_001**: max=18.60ms, p95=18.60ms, misses=0
- **vehicle_002**: max=18.60ms, p95=18.60ms, misses=0
- **vehicle_003**: max=18.60ms, p95=18.60ms, misses=0
- **vehicle_004**: max=18.60ms, p95=18.60ms, misses=0
- **vehicle_005**: max=18.60ms, p95=18.60ms, misses=0
- **vehicle_006**: max=18.60ms, p95=18.60ms, misses=0
- **vehicle_007**: max=18.60ms, p95=18.60ms, misses=0
- **vehicle_008**: max=18.60ms, p95=18.60ms, misses=0
- **vehicle_009**: max=18.60ms, p95=18.60ms, misses=0
- **vehicle_010**: max=18.60ms, p95=18.60ms, misses=0


Top 10 vehicles by deadline miss rate:

- **vehicle_001**: miss_rate=0.00%, packets=154
- **vehicle_002**: miss_rate=0.00%, packets=154
- **vehicle_003**: miss_rate=0.00%, packets=154
- **vehicle_004**: miss_rate=0.00%, packets=154
- **vehicle_005**: miss_rate=0.00%, packets=154
- **vehicle_006**: miss_rate=0.00%, packets=154
- **vehicle_007**: miss_rate=0.00%, packets=154
- **vehicle_008**: miss_rate=0.00%, packets=154
- **vehicle_009**: miss_rate=0.00%, packets=154
- **vehicle_010**: miss_rate=0.00%, packets=154


---

## Distribution Analysis

### Latency Histogram (Approximate)

- 0-5ms: 6021 packets (39.0%)
- 5-10ms: 1000 packets
- 10-15ms: 400 packets
- 15-20ms: 8000 packets
- 20ms+: 0 packets

---

## Conclusion

**Scheduler:** EDF

### Performance Summary
- Mean E2E latency is 12.26ms
- 15421 out of 15421 packets meet their deadlines
- Miss rate is 0.00%
- CPU processing contributes 5.93ms (48.3%)
- Radio adds 2.65ms
- 58.4% of traffic is offloaded to MEC

### Readiness for Step 8 (Baselines)
✅ End-to-end metrics complete and validated
✅ All layers integrated (CPU → Radio → MEC)
✅ Per-vehicle and per-traffic-type analysis available
✅ Emergency traffic analyzed and safe
✅ Ready for baseline comparison experiments

---

**Report Generated:** 2026-12-06 at 15:33 UTC
**Scheduler Type:** EDF
