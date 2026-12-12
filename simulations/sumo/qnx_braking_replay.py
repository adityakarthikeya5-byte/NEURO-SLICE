"""Offline QNX completion-command replay in SUMO; simulation only."""
import argparse
import csv
import json
import math
import os
import sys
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent
if os.environ.get('SUMO_HOME'):
    sys.path.insert(0, str(Path(os.environ['SUMO_HOME']) / 'tools'))
import traci


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--policy', choices=['fixed','adaptive'], default='fixed')
    p.add_argument('--headless', action='store_true')
    p.add_argument('--playback', type=float, default=0.5)
    p.add_argument('--demo-speed-kmh', type=float, default=None)
    p.add_argument('--hold-view', type=float, default=5.0)
    a = p.parse_args()
    import hashlib
    qnx = BASE.parents[1] / 'NEURO-SLICE-QNX-Integrated'
    manifest = json.loads((qnx/'qnx_status.json').read_text())['source_manifest']
    if hashlib.sha256((BASE/'four_slice_received.csv').read_bytes()).hexdigest() != manifest['sha256']:
        raise ValueError('Network trace does not match QNX input')
    followers = {str(i): f'Follower_{i}' for i in range(1, 4)}
    command_file = qnx/'results'/f'qnx_braking_first_live_{a.policy}.csv'
    alerts = {}
    with command_file.open(newline='') as f:
        for r in csv.DictReader(f):
            v = r['receiver']
            if v not in followers.values() or r['command'] != 'BRAKE' or v in alerts:
                raise ValueError('Unexpected command row: '+str(r))
            alerts[v] = {'command_ms': int(r['command_time_us']) / 1000, 'status': 'ON_TIME' if r['end_to_end_on_time']=='1' else 'LATE', 'packet_id': r['network_packet_id']}
    if set(alerts) != set(followers.values()):
        raise ValueError('Missing follower commands')
    if not alerts:
        print('WARNING: no follower EBA receptions; no network-triggered follower braking will be issued.')
    exe = 'sumo' if a.headless else 'sumo-gui'
    cmd = [exe, '-c', str(BASE/'neuro_slice.sumocfg'), '-r', str(BASE/'braking_demo.rou.xml'), '--step-length', '0.01', '--end', '20']
    if not a.headless:
        cmd += ['--start', '--delay', '0']
    step = 0.01
    if a.playback <= 0 or (a.demo_speed_kmh is not None and a.demo_speed_kmh <= 0):
        p.error("Playback and demo speed must be positive")
    applied = {}
    brake_start = {}
    stopped = set()
    lead_applied = False
    observed = set()
    collisions = set()
    traci.start(cmd)
    try:
        with (BASE/f'qnx_braking_{a.policy}_results.csv').open('w', newline='') as f:
            w = csv.writer(f)
            w.writerow(['time_s','vehicle_id','speed_kmh','acceleration_mps2','lane_position_m','lane_id','state','qnx_command_ms','network_packet_id','deadline_status'])
            while traci.simulation.getTime() < 20 - 1e-8:
                wall = time.monotonic()
                traci.simulationStep()
                t = traci.simulation.getTime()
                ids = set(traci.vehicle.getIDList())
                for v in ids - observed:
                    if a.demo_speed_kmh is not None:
                        traci.vehicle.setMaxSpeed(v, min(traci.vehicle.getMaxSpeed(v), a.demo_speed_kmh / 3.6))
                observed.update(ids)
                collisions.update(traci.simulation.getCollidingVehiclesIDList())
                if not lead_applied and t >= 12 and 'Emergency_Car' in ids:
                    traci.vehicle.slowDown('Emergency_Car', 0, 3.0)
                    brake_start['Emergency_Car'] = t
                    lead_applied = True
                    print(f'Lead braking command at {t:.3f} s')
                for v, r in alerts.items():
                    if v in ids and v not in applied and t*1000+1e-6 >= r['command_ms']:
                        # A late alert triggers an illustrative replay command, not a real safety decision.
                        traci.vehicle.slowDown(v, 0, 3.0)
                        brake_start[v] = t
                        applied[v] = t*1000
                        print(f'{v}: QNX completion at {r["command_ms"]:.3f} ms, command at {t*1000:.3f} ms, {r["status"]}')
                for v in ids.intersection(brake_start):
                    if t >= brake_start[v] + 3.0 or traci.vehicle.getSpeed(v) < 0.05:
                        traci.vehicle.setSpeed(v, 0.0)
                        if traci.vehicle.getSpeed(v) < 0.05:
                            stopped.add(v)
                for v in sorted(ids):
                    r = alerts.get(v) if v in applied else None
                    state = 'QNX_BRAKE' if r else ('LEAD_BRAKE' if v=='Emergency_Car' and lead_applied else 'NORMAL_CAR_FOLLOWING')
                    w.writerow([round(t,3), v, traci.vehicle.getSpeed(v)*3.6, traci.vehicle.getAcceleration(v), traci.vehicle.getLanePosition(v), traci.vehicle.getLaneID(v), state, r['command_ms'] if r else '', r['packet_id'] if r else '', r['status'] if r else ''])
                if not a.headless:
                    time.sleep(max(0.0, step / a.playback - (time.monotonic() - wall)))
        if not a.headless:
            time.sleep(max(0.0, a.hold_view))
    finally:
        traci.close()
    summary = {'source': str(command_file.name), 'policy': a.policy, 'mode':'offline QNX completion timestamp replay, simulation only', 'lead_braking_command_issued':lead_applied,'followers':{v:{'first_alert':alerts.get(v),'command_ms':applied.get(v)} for v in followers.values()},'observed_vehicles':sorted(observed),'collision_vehicle_ids':sorted(collisions),'step_ms':step*1000}
    summary.update({'demo_speed_kmh':a.demo_speed_kmh, 'stopped_vehicle_ids':sorted(stopped), 'missing_follower_commands':sorted(set(followers.values())-set(applied)), 'mobility_changed':a.demo_speed_kmh is not None})
    (BASE/f'qnx_braking_{a.policy}_summary.json').write_text(json.dumps(summary,indent=2))
    print(json.dumps(summary,indent=2))
    print('Saved policy-specific QNX braking results and summary')

if __name__=='__main__':
    main()
