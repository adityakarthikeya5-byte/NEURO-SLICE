
import traci
import csv
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent

traci.start([
    "sumo-gui",
    "-c", str(BASE / "neuro_slice.sumocfg"),
    "--start",
    "--quit-on-end"
])

brake_vehicle = None
brake_time = None
released = False

try:
    with open(BASE / "vehicle_data.csv", "w", newline="") as file:
        writer = csv.writer(file)

        writer.writerow([
            "time_s",
            "vehicle_id",
            "speed_mps",
            "acceleration_mps2",
            "x_position",
            "y_position",
            "event"
        ])

        while traci.simulation.getTime() < 180:
            traci.simulationStep()

            current_time = traci.simulation.getTime()
            vehicles = traci.vehicle.getIDList()
            event_vehicle = None

            if current_time >= 20 and brake_vehicle is None:
                candidates = [
                    v for v in vehicles
                    if 150 < traci.vehicle.getLanePosition(v) < 700
                    and traci.vehicle.getSpeed(v) > 20
                ]

                if candidates:
                    brake_vehicle = candidates[0]
                    brake_time = current_time

                    traci.vehicle.setColor(
                        brake_vehicle, (255, 0, 0, 255)
                    )

                    traci.vehicle.slowDown(
                        brake_vehicle, 5.0, 3.0
                    )

                    event_vehicle = brake_vehicle

                    print("EMERGENCY BRAKING EVENT")
                    print("Vehicle:", brake_vehicle)
                    print("Time:", brake_time, "seconds")

            if (
                brake_vehicle in vehicles
                and not released
                and current_time >= brake_time + 5
            ):
                traci.vehicle.setSpeed(brake_vehicle, -1)
                released = True

            for vehicle in vehicles:
                speed = traci.vehicle.getSpeed(vehicle)
                acceleration = traci.vehicle.getAcceleration(vehicle)
                x, y = traci.vehicle.getPosition(vehicle)

                event = (
                    "EBA_TRIGGER"
                    if vehicle == event_vehicle
                    else "NORMAL"
                )

                writer.writerow([
                    current_time,
                    vehicle,
                    speed,
                    acceleration,
                    x,
                    y,
                    event
                ])

            time.sleep(0.05)

finally:
    traci.close()

print("Simulation completed.")
print("Vehicle data saved to vehicle_data.csv")
