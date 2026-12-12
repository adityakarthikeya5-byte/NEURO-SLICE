"""Read saved experimental outputs; no live simulator connection is implied."""
import csv, hashlib, json
from pathlib import Path
from collections import Counter
ROOT=Path(__file__).resolve().parents[1]
SUMO=ROOT/'simulations'/'sumo'
QNX=ROOT/'NEURO-SLICE-QNX-Integrated'
def read_json(p): return json.loads(p.read_text(encoding='utf-8-sig'))
def rows(p):
    with p.open(newline='',encoding='utf-8-sig') as f: return list(csv.DictReader(f))
def get_results():
    q=read_json(QNX/'qnx_status.json')
    digest=hashlib.sha256((SUMO/'four_slice_received.csv').read_bytes()).hexdigest()
    matched=digest==q['source_manifest']['sha256']
    trace=rows(SUMO/'four_slice_received.csv'); offered=rows(SUMO/'four_slice_offered.csv')
    received=Counter(r['traffic_type'] for r in trace); expected=Counter(r['traffic_type'] for r in offered); expected['EBA']*=3
    network=[]
    for k,n in expected.items():
        rs=[r for r in trace if r['traffic_type']==k]; on=sum(r['status']=='ON_TIME' for r in rs)
        network.append(dict(traffic=k,expected=n,received=len(rs),on_time=on,pdr_percent=100*len(rs)/n,mean_latency_ms=sum(float(r['delay_ms']) for r in rs)/len(rs) if rs else None))
    native=[dict(scenario=r['scenario'],response_us=(int(r['emergency_start_ns'])-int(r['alert_release_ns']))/1000,verified=r['expected_order_verified']=='1') for r in rows(QNX/'results/native/native_priority.csv')]
    return dict(sumo_validated={policy:read_json(SUMO/f'qnx_braking_{policy}_summary.json') for policy in ('fixed','adaptive') if (SUMO/f'qnx_braking_{policy}_summary.json').is_file()},qnx=q,trace_match=matched,network=network,network_comparison=rows(SUMO/'final_network_comparison.csv'),prediction=read_json(SUMO/'sumo_prediction_results.json'),ppo=read_json(SUMO/'four_slice_ai_results.json'),ppo_v3=read_json(SUMO/'ppo_v3_results.json'),sumo=read_json(SUMO/'network_braking_summary.json'),native=native,stress=read_json(QNX/'results/stress/stress_live_verified.json'))
def get_replay(policy):
    if policy not in ('fixed','adaptive'): raise ValueError('Unknown policy')
    manifest=read_json(QNX/'qnx_status.json')['source_manifest']
    if hashlib.sha256((SUMO/'four_slice_received.csv').read_bytes()).hexdigest()!=manifest['sha256']: raise ValueError('Network trace does not match QNX input')
    cmds=rows(QNX/'results'/f'qnx_braking_first_live_{policy}.csv')
    events=[]
    for r in cmds:
        mapping={m['network_packet_id']:m for m in rows(QNX/'qnx/data'/r['receiver']/'packet_map.csv')}
        m=mapping[r['network_packet_id']]
        events.append(dict(vehicle=r['receiver'],packet=r['network_packet_id'],tx_us=int(m['tx_us']),rx_us=int(m['rx_us']),command_us=int(r['command_time_us']),on_time=r['end_to_end_on_time']=='1'))
    # The original network-only SUMO run is NOT a QNX-command mobility run.
    path=SUMO/f'qnx_braking_{policy}_results.csv'; summary_path=SUMO/f'qnx_braking_{policy}_summary.json'
    integrated=path.is_file() and summary_path.is_file()
    if not integrated: path=SUMO/'network_braking_results.csv'
    frames={}
    for r in rows(path):
        t=float(r['time_s']); tick=round(t*100)
        if tick%10!=0 and tick not in (1,1201,1202,1502): continue
        frames.setdefault(t,[]).append(dict(id=r['vehicle_id'],speed=round(float(r['speed_kmh']),2),position=round(float(r['lane_position_m']),2),lane=r['lane_id'],state=r['state']))
    return dict(policy=policy,events=events,frames=[dict(t=t,vehicles=v) for t,v in sorted(frames.items())],mobility_source='QNX-command SUMO replay' if integrated else 'Original network-only SUMO replay (reference mobility)',integrated=integrated,summary=read_json(summary_path) if integrated else None)
