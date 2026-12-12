import pandas as pd

profiles = {
    "CAM": (2000, 16.67, 20, 2),
    "LiDAR": (12000, 12.5, 50, 3),
    "CPM": (1500, 100, 10, 4),
    "HD Map": (12000, 250, 500, 1)
}

vehicles = [
    "Emergency_Car",
    "Follower_1",
    "Follower_2",
    "Follower_3",
    "Other_Car_1",
    "Other_Car_2",
    "Other_Car_3"
]

records = []

for v, name in enumerate(vehicles):
    for traffic, profile in profiles.items():
        size, interval, deadline, priority = profile

        t = 1.0 + v * 0.001

        while t < 13.0:
            records.append({
                "timestamp": round(t * 1000, 6),
                "vehicle_id": name,
                "traffic_type": traffic,
                "event_type": "normal",
                "event_id": "",
                "packet_size_bits": size * 8,
                "deadline_ms": deadline,
                "priority": priority
            })

            t += interval / 1000.0

for i in range(5):
    records.append({
        "timestamp": 12000 + i,
        "vehicle_id": "Emergency_Car",
        "traffic_type": "EBA",
        "event_type": "emergency",
        "event_id": "EBA_1",
        "packet_size_bits": 2000,
        "deadline_ms": 3,
        "priority": 5
    })

df = pd.DataFrame(records)
df = df.sort_values("timestamp").reset_index(drop=True)

df.to_csv("ns3_matching_traffic.csv", index=False)

print("=" * 50)
print("NEURO-SLICE MATCHING TRAFFIC DATA")
print("=" * 50)
print("Vehicles:", df.vehicle_id.nunique())
print("Total packets:", len(df))
print(df.traffic_type.value_counts())
print("Emergency event: 12000 ms")
print("Saved: ns3_matching_traffic.csv")
