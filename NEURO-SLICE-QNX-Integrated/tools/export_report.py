import argparse,csv,json,statistics
from pathlib import Path
p=argparse.ArgumentParser(); p.add_argument('data',type=Path); p.add_argument('results',type=Path); p.add_argument('--out',type=Path,default=Path('qnx_status.json')); p.add_argument('--target',required=True,help='Operator-reported target name/OS'); a=p.parse_args()
def read(p):
    with p.open(newline='',encoding='utf-8-sig') as f: return list(csv.DictReader(f))
manifest=json.loads((a.data/'manifest.json').read_text()); report={'source_manifest':manifest,'target_operator_reported':a.target,'verification':'imported replay report; target execution not independently verified','runs':[]}
for dest in manifest['endpoints']:
    mapping={r['job_id']:r for r in read(a.data/dest/'packet_map.csv')}
    for mode in ('model','live'):
        for policy in ('fixed','adaptive'):
            prefix=a.results/dest/f'{mode}_{policy}'; jp=Path(str(prefix)+'_jobs.csv'); wp=Path(str(prefix)+'_windows.csv')
            if not jp.exists() and not wp.exists(): continue
            jobs=read(jp); windows=read(wp)
            if len(jobs)!=len(mapping) or {r['packet_id'] for r in jobs}!=set(mapping): raise ValueError(f'Job mapping mismatch: {prefix}')
            delays=[]; misses=0; eba=[]
            for r in jobs:
                m=mapping[r['packet_id']]; finish=int(r['finish_us']) if r['finish_us'] else None
                if int(r['release_us'])!=int(m['rx_us']): raise ValueError('Release mismatch')
                if finish is not None: delays.append(finish-int(m['rx_us']))
                passed=finish is not None and finish<=int(m['end_to_end_deadline_us']) and m['network_status'].upper()=='ON_TIME'; misses+=not passed
                if m['traffic_type']=='EBA': eba.append({'network_packet_id':m['network_packet_id'],'network_status':m['network_status'],'ecu_outcome':r['outcome'],'finish_us':finish,'end_to_end_on_time':passed})
            report['runs'].append({'endpoint':dest,'mode':mode,'policy':policy,'jobs':len(jobs),'local_deadline_misses':sum(r['outcome']!='on_time' for r in jobs),'combined_deadline_misses_received_only':misses,'mean_completed_ecu_latency_ms':statistics.mean(delays)/1000 if delays else None,'budget_overrun_rows':sum(int(w['overrun_us'])>0 for w in windows),'eba':eba})
if not report['runs']: raise SystemExit('No result pairs found')
a.out.write_text(json.dumps(report,indent=2),encoding='utf-8'); print(a.out)
