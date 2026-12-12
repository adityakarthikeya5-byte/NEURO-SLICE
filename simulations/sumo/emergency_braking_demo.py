
import traci
import time
import csv
from pathlib import Path

BASE = Path(__file__).resolve().parent

# Vehicle colors
BLUE = (0, 0, 255, 255)
RED = (255, 0, 0, 255)
ORANGE = (255, 165, 0, 255)
GREEN = (0, 200, 0, 255)

LEADER = "Emergency_Car"

FOLLOWERS = [
    "Follower_1",
    "Follower_2",
    "Follower_3"
]

GROUP = [LEADER] + FOLLOWERS

# Create demonstration route with uniform spacing

route_xml = """
<routes>

    <vType id="demo_car"
           accel="2.6"
           decel="4.5"
           length="5"
           width="1.8"
           minGap="12"
           tau="1.0"
           maxSpeed="20"
           speedFactor="1"
           sigma="0"
           guiShape="passenger"
           color="0,0,255"/>

    <route id="highway" edges="E0"/>

    <vehicle id="Emergency_Car"
             type="demo_car"
             route="highway"
             depart="0"
             departLane="0"
             departPos="180"
             departSpeed="20"/>

    <vehicle id="Follower_1"
             type="demo_car"
             route="highway"
             depart="0"
             departLane="0"
             departPos="135"
             departSpeed="20"/>

    <vehicle id="Follower_2"
             type="demo_car"
             route="highway"
             depart="0"
             departLane="0"
             departPos="90"
             departSpeed="20"/>

    <vehicle id="Follower_3"
             type="demo_car"
             route="highway"
             depart="0"
             departLane="0"
             departPos="45"
             departSpeed="20"/>

    <vehicle id="Other_Car_1"
             type="demo_car"
             route="highway"
             depart="0"
             departLane="1"
             departPos="157.5"
             departSpeed="20"/>

    <vehicle id="Other_Car_2"
             type="demo_car"
             route="highway"
             depart="0"
             departLane="1"
             departPos="112.5"
             departSpeed="20"/>

    <vehicle id="Other_Car_3"
             type="demo_car"
             route="highway"
             depart="0"
             departLane="1"
             departPos="67.5"
             departSpeed="20"/>

</routes>
"""

# Save the demonstration route file

route_file = BASE / "braking_demo.rou.xml"

route_file.write_text(
    route_xml,
    encoding="utf-8"
)

# Start SUMO

traci.start([
    "sumo-gui",
    "-c", str(BASE / "neuro_slice.sumocfg"),
    "--route-files", str(route_file),
    "--end", "40",
    "--start"
])

braking_started = False
warning_sent = False
holding = False
recovered = False

initialized = set()
brake_time = None

print("=" * 60)
print("NEURO-SLICE: EMERGENCY BRAKING DEMONSTRATION")
print("=" * 60)

print("BLUE   : Normal driving")
print("RED    : Emergency braking")
print("ORANGE : Following vehicles responding")
print("GREEN  : Recovery")

print("=" * 60)
print("Initial vehicle separation: 45 metres")
print("Initial bumper-to-bumper gap: 40 metres")
print("Minimum vehicle gap: 12 metres")
print("=" * 60)

try:

    with open(
        BASE / "braking_demo_results.csv",
        "w",
        newline=""
    ) as file:

        writer = csv.writer(file)

        writer.writerow([
            "time_s",
            "vehicle_id",
            "speed_kmph",
            "acceleration_mps2",
            "lane_position_m",
            "lane_id",
            "state"
        ])

        while traci.simulation.getTime() < 40:

            traci.simulationStep()

            t = traci.simulation.getTime()

            vehicles = set(
                traci.vehicle.getIDList()
            )

            # Initialize vehicles

            for v in vehicles - initialized:

                # Prevent unnecessary lane changes
                traci.vehicle.setLaneChangeMode(
                    v, 512
                )

                traci.vehicle.setColor(
                    v, BLUE
                )

                initialized.add(v)

            # STAGE 1: EMERGENCY BRAKING

            if (
                t >= 12
                and not braking_started
                and set(GROUP).issubset(vehicles)
            ):

                braking_started = True
                brake_time = t

                traci.vehicle.setColor(
                    LEADER, RED
                )

                # Reduce speed from 20 m/s to 2 m/s

                traci.vehicle.slowDown(
                    LEADER, 2, 4
                )

                print(
                    f"\n[{t:.1f}s] EMERGENCY BRAKING!"
                )

                print(
                    "Red vehicle is slowing down."
                )

            # STAGE 2: SIMULATED WARNING RESPONSE

            if (
                braking_started
                and not warning_sent
                and t >= brake_time + 0.5
            ):

                warning_sent = True

                for v in FOLLOWERS:

                    if v in vehicles:

                        traci.vehicle.setColor(
                            v, ORANGE
                        )

                        traci.vehicle.slowDown(
                            v, 2, 4
                        )

                        print(
                            f"[{t:.1f}s] {v}: "
                            "Simulated warning received."
                        )

                        print(
                            f"{v} is braking."
                        )

            # STAGE 3: MAINTAIN LOW SPEED

            if (
                warning_sent
                and not holding
                and t >= brake_time + 5
            ):

                holding = True

                for v in GROUP:

                    if v in vehicles:

                        traci.vehicle.setSpeed(
                            v, 2
                        )

                print(
                    "\nAffected vehicles are "
                    "maintaining slow speed."
                )

            # STAGE 4: RECOVERY

            if (
                holding
                and not recovered
                and t >= brake_time + 14
            ):

                recovered = True

                for v in GROUP:

                    if v in vehicles:

                        traci.vehicle.setColor(
                            v, GREEN
                        )

                        # Return to normal SUMO driving

                        traci.vehicle.setSpeed(
                            v, -1
                        )

                print(
                    f"\n[{t:.1f}s] RECOVERY"
                )

                print(
                    "Vehicles resume normal driving."
                )

            # Record vehicle data

            for v in sorted(vehicles):

                state = "NORMAL"

                if v in GROUP:

                    if recovered:
                        state = "RECOVERY"

                    elif (
                        v == LEADER
                        and braking_started
                    ):
                        state = "EMERGENCY_BRAKING"

                    elif (
                        v in FOLLOWERS
                        and warning_sent
                    ):
                        state = "WARNING_RESPONSE"

                speed = traci.vehicle.getSpeed(v)

                acceleration = (
                    traci.vehicle.getAcceleration(v)
                )

                position = (
                    traci.vehicle.getLanePosition(v)
                )

                lane = traci.vehicle.getLaneID(v)

                writer.writerow([
                    round(t, 2),
                    v,
                    round(speed * 3.6, 2),
                    round(acceleration, 3),
                    round(position, 2),
                    lane,
                    state
                ])

            # Slow down playback for clear visualization

            time.sleep(0.12)

finally:

    traci.close()

print("\n" + "=" * 60)
print("DEMONSTRATION COMPLETED")
print("Results saved: braking_demo_results.csv")
print("=" * 60)
