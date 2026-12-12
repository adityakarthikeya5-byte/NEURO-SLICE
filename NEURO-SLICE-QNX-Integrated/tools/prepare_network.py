"""Build one independent ECU workload per network receiving endpoint."""
import argparse,csv,json,hashlib,math
from pathlib import Path
from decimal import Decimal, ROUND_HALF_UP
P=argparse.ArgumentParser(); P.add_argument('received',type=Path); P.add_argument('--out',type=Path,default=Path('qnx/data')); a=P.parse_args()
profiles={'EBA':(0,250),'CAM':(0,2000),'LiDAR':(1,12000),'CPM':(2,1500),'HD Map':(3,12000)}
names=['Emergency_Car','Follower_1','Follower_2','Follower_3','Other_Car_1','Other_Car_2','Other_Car_3']
def us(v): return int((Decimal(v)*1000).to_integral_value(rounding=ROUND_HALF_UP))
def write(p,header,rows):
    with p.open('w',newline='',encoding='utf-8') as f:
        w=csv.writer(f,lineterminator='\n'); w.writerow(header); w.writerows(rows)
with a.received.open(encoding='utf-8-sig',newline='') as f: rows=list(csv.DictReader(f))
if not rows: raise SystemExit('Empty network log')
groups={}; seen=set()
for r in rows:
    dest=r['receiver'].strip(); dest=names[int(dest)] if dest.isdigit() and int(dest)<len(names) else dest
    if dest not in names+['EDGE']: raise ValueError('Unknown receiver '+dest)
    typ=r['traffic_type']; part,size=profiles[typ]; tx,rx,d=map(us,(r['tx_ms'],r['rx_ms'],r['deadline_ms']))
    if not (0<=tx<=rx and d>0 and rx+d<=30_000_000): raise ValueError('Invalid time: '+str(r))
    key=(r['packet_id'],dest)
    if key in seen: raise ValueError('Duplicate packet/receiver '+str(key))
    seen.add(key); groups.setdefault(dest,[]).append((rx,tx,d,part,math.ceil(size*8/10),r))
a.out.mkdir(parents=True,exist_ok=True)
manifest={'source':a.received.name,'sha256':hashlib.sha256(a.received.read_bytes()).hexdigest(),'cpu_rate_bits_per_ms':10000,'deadline_policy':'local ECU deadline = receive time + original class deadline; combined deadline = original transmit time + original class deadline','budget_policy':'previous 10 ms received CPU demand, 10% floor each, 60% demand-proportional; equal when no previous demand','endpoints':{}}
for dest,items in sorted(groups.items()):
    folder=a.out/dest; folder.mkdir(exist_ok=True); items.sort(key=lambda x:x[0]); jobs=[]; mapping=[]; demand={}
    for i,(rx,tx,d,p,work,r) in enumerate(items,1):
        jobs.append((i,rx,p,work,rx+d)); mapping.append((i,r['packet_id'],r['traffic_type'],r['sender'],dest,tx,rx,tx+d,r['status']))
        demand.setdefault(rx//10000,[0]*4)[p]+=work
    end=max(j[-1] for j in jobs); budgets=[]
    for k in range((end+9999)//10000):
        prev=demand.get(k-1,[0]*4); total=sum(prev)
        if not total: shares=[250]*4
        else:
            shares=[100+600*x//total for x in prev]
            for i in sorted(range(4),key=lambda i:600*prev[i]%total,reverse=True)[:1000-sum(shares)]: shares[i]+=1
        budgets.append((k*10000,10000,*shares))
    write(folder/'workload.csv',['packet_id','release_us','partition','work_us','deadline_us'],jobs)
    write(folder/'budgets.csv',['window_start_us','window_us','safety','perception','cooperative','mapping'],budgets)
    write(folder/'packet_map.csv',['job_id','network_packet_id','traffic_type','sender','receiver','tx_us','rx_us','end_to_end_deadline_us','network_status'],mapping)
    manifest['endpoints'][dest]={'received_jobs':len(jobs),'eba_jobs':sum(m[2]=='EBA' for m in mapping)}
(a.out/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8'); print(json.dumps(manifest,indent=2))
