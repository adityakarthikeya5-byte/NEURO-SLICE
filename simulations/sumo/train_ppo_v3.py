"""NEURO-SLICE PPO V3: offline deadline-aware queue replay, not a 5G scheduler.
Run in the original SUMO directory. Existing files are not overwritten.
"""
import argparse, csv, heapq, json, math
from collections import Counter, defaultdict
from pathlib import Path
import numpy as np
import torch
from torch import nn
from torch.distributions import Categorical

NAMES = ['safety','perception','cooperative','mapping']
CLASSES = ['EBA','CAM','LiDAR','CPM','HD Map']
SLICE = [0,0,1,2,3]
BITS = [2000,16000,96000,12000,96000]
DEAD = [3,20,50,10,500]
ACTIONS = np.full((5,4), .15)
for i in range(4): ACTIONS[i,i] = .55
ACTIONS[4] = .25
LABELS = NAMES + ['balanced']
WINDOW = 10
CAPACITY = 100000.0 # bits/ms, simplified shared link
# Fixed, declared class importance; not adjusted on held-out tests.
WEIGHTS = np.array([8., 1., 3., 1.5, 2.])

class ActorCritic(nn.Module):
    def __init__(self):
        super().__init__()
        self.body = nn.Sequential(nn.Linear(13,64),nn.Tanh(),nn.Linear(64,64),nn.Tanh())
        self.actor = nn.Linear(64,5)
        self.critic = nn.Linear(64,1)
    def forward(self,x):
        h = self.body(x)
        return self.actor(h), self.critic(h).squeeze(-1)

def synthetic(seed):
    rng = np.random.default_rng(seed)
    end = 2000
    arrivals=[]
    # Moderate, underloaded and overloaded intervals, each slice may dominate.
    rates=np.ones(4)*8
    for t in range(end):
        if t%200==0:
            mode=int(rng.integers(0,6))
            rates=rng.uniform(3,16,4)
            if mode<4: rates[mode]=rng.uniform(35,100)
            elif mode==4: rates*=2.5
            else: rates*=.25
        for s,k in enumerate([1,2,3,4]):
            for _ in range(rng.poisson(rates[s]*1000/BITS[k])):
                arrivals.append((t,k,BITS[k],DEAD[k]))
        # Independent emergency bursts, not tied to the dominant slice.
        if t%50==0 and rng.random()<.12:
            for j in range(5): arrivals.append((t+j,0,BITS[0],DEAD[0]))
    return arrivals, 0, end, {}, seed

class Replay:
    def __init__(self, spec, guard=True):
        packets,self.start,self.end,self.forecasts,seed=spec
        self.guard=guard
        self.rng=np.random.default_rng(seed+100000)
        self.arr=defaultdict(list)
        self.generated=np.zeros(5,dtype=int)
        self.delivered=np.zeros(5,dtype=int)
        self.missed=np.zeros(5,dtype=int)
        self.q=[[] for _ in NAMES]
        self.last=np.zeros(4)
        self.t=self.start
        self.guard_ms=0
        self.actions=Counter()
        self.latencies=[]
        self.log=[]
        self.service_bits=np.zeros(4)
        self.drain_end=self.end+max(DEAD)
        for j,(t,k,b,d) in enumerate(packets):
            if self.start<=t<self.end:
                self.arr[t].append((t+d,j,float(b),t,k))
                self.generated[k]+=1
        self.estimate=np.zeros(4)
    def observe(self):
        # Forecasts must be tagged with the decision time, not future observations.
        # Missing forecasts fall back to the last fully observed window.
        if self.t in self.forecasts:
            self.estimate=np.maximum(self.forecasts[self.t],0)
        else:
            self.estimate=self.last.copy()
            if not self.forecasts:
                self.estimate=np.maximum(0,self.estimate*self.rng.lognormal(0,.25,4)+self.rng.normal(0,.5,4))
        qbits=np.array([sum(p[2] for p in q) for q in self.q])
        # Demand relative to remaining deadline, capped for stable inference.
        urgency=np.array([sum(p[2]/max(1,p[0]-self.t) for p in q)/CAPACITY for q in self.q])
        emergency=float(any(p[4]==0 for p in self.q[0]))
        return np.array([*np.log1p(qbits/1000),*np.log1p(self.estimate),*np.log1p(urgency),emergency],dtype=np.float32)
    def step(self,action):
        action=int(action)
        begin=self.t
        self.actions[LABELS[action]]+=1
        before_d=self.delivered.copy(); before_m=self.missed.copy()
        guard_before=self.guard_ms
        arrivals=np.zeros(4)
        share_sum=np.zeros(4)
        for t in range(begin,min(begin+WINDOW,self.drain_end)):
            for p in self.arr.get(t,()):
                s=SLICE[p[4]]; heapq.heappush(self.q[s],p); arrivals[s]+=1
            for q in self.q:
                while q and q[0][0]<=t: self.missed[heapq.heappop(q)[4]]+=1
            shares=ACTIONS[action]
            # Explicit override only after an EBA has actually arrived.
            if self.guard and any(p[4]==0 for p in self.q[0]):
                shares=ACTIONS[0]; self.guard_ms+=1
            share_sum+=shares
            for s,q in enumerate(self.q):
                rate=CAPACITY*shares[s]; budget=rate; elapsed=0.
                while q and budget>1e-7:
                    deadline,j,b,arrival,k=heapq.heappop(q)
                    available=max(0.,min(budget,(deadline-t-elapsed)*rate))
                    used=min(b,available); budget-=used; elapsed+=used/rate
                    self.service_bits[s]+=used
                    if used>=b-1e-7:
                        self.delivered[k]+=1; self.latencies.append(t+elapsed-arrival)
                    elif deadline<=t+elapsed+1e-8:
                        self.missed[k]+=1
                    else:
                        heapq.heappush(q,(deadline,j,b-used,arrival,k)); break
                while q and q[0][0]<=t+1: self.missed[heapq.heappop(q)[4]]+=1
        self.t=min(begin+WINDOW,self.drain_end)
        self.last=arrivals
        d=self.delivered-before_d; m=self.missed-before_m
        # Weighted class delivery/miss reward plus queue pressure.
        reward=(np.dot(WEIGHTS,d)-2*np.dot(WEIGHTS,m))/20
        reward-=.02*sum(np.log1p(sum(p[2] for p in q)/1000) for q in self.q)
        self.log.append([begin,LABELS[action],*ACTIONS[action],self.guard_ms-guard_before,*(share_sum/(self.t-begin))])
        done=self.t>=self.drain_end
        return self.observe(),float(reward),done
    def metrics(self):
        pending=self.generated-self.delivered-self.missed
        assert np.all(pending>=0)
        total=int(self.generated.sum()); miss=int(self.missed.sum())
        return {'generated':total,'on_time':int(self.delivered.sum()),'missed':miss,'pending':int(pending.sum()),'miss_rate_percent':100*miss/max(total,1),'weighted_misses':float(np.dot(WEIGHTS,self.missed)),'guard_ms':self.guard_ms,'actions':dict(self.actions),'by_class':{c:{'generated':int(self.generated[k]),'on_time':int(self.delivered[k]),'missed':int(self.missed[k]),'pending':int(pending[k])} for k,c in enumerate(CLASSES)}}

def train(model,episodes):
    opt=torch.optim.Adam(model.parameters(),lr=3e-4)
    # Warm-start from causal heuristic demonstrations on training-only seeds.
    demo_x=[]; demo_a=[]
    for seed in range(500,520):
        env=Replay(synthetic(seed),guard=True); state=env.observe(); done=False
        while not done:
            a=heuristic(env,state); demo_x.append(state); demo_a.append(a)
            state,_,done=env.step(a)
    dx=torch.tensor(np.asarray(demo_x)); da=torch.tensor(demo_a)
    for _ in range(12):
        for idx in torch.randperm(len(dx)).split(128):
            logits,_=model(dx[idx]); loss=nn.functional.cross_entropy(logits,da[idx])
            opt.zero_grad(); loss.backward(); opt.step()
    for ep in range(episodes):
        env=Replay(synthetic(42+ep),guard=True); state=env.observe(); done=False
        xs=[]; acts=[]; logs=[]; vals=[]; rewards=[]; teacher=[]
        while not done:
            with torch.no_grad():
                logits,v=model(torch.from_numpy(state)); dist=Categorical(logits=logits); a=dist.sample()
            teacher.append(heuristic(env,state)); xs.append(state); acts.append(a.item()); logs.append(dist.log_prob(a).item()); vals.append(v.item())
            state,r,done=env.step(a.item()); rewards.append(r)
        adv=np.zeros(len(rewards),dtype=np.float32); gae=0.
        for i in reversed(range(len(rewards))):
            nxt=vals[i+1] if i+1<len(vals) else 0.
            gae=rewards[i]+.99*nxt-vals[i]+.99*.95*gae; adv[i]=gae
        x=torch.tensor(np.asarray(xs)); a=torch.tensor(acts); old=torch.tensor(logs)
        teach=torch.tensor(teacher); target=torch.tensor(adv+np.asarray(vals,dtype=np.float32)); advantage=torch.tensor((adv-adv.mean())/(adv.std()+1e-8))
        for _ in range(4):
            for idx in torch.randperm(len(xs)).split(64):
                logits,v=model(x[idx]); dist=Categorical(logits=logits)
                ratio=(dist.log_prob(a[idx])-old[idx]).exp()
                loss=-torch.minimum(ratio*advantage[idx],ratio.clamp(.8,1.2)*advantage[idx]).mean()+.5*(v-target[idx]).square().mean()-.025*dist.entropy().mean()
                loss += .5*nn.functional.cross_entropy(logits,teach[idx])
                opt.zero_grad(); loss.backward(); nn.utils.clip_grad_norm_(model.parameters(),.5); opt.step()
        if ep==0 or (ep+1)%10==0 or ep+1==episodes:
            print(f'Episode {ep+1}/{episodes}: misses={env.missed.sum()}, reward={sum(rewards):.2f}',flush=True)

def heuristic(env,state):
    # Causal comparison: prioritize estimated demand and deadline pressure.
    q=np.expm1(state[:4])*1000; pred=np.expm1(state[4:8]); urg=np.expm1(state[8:12])
    demand=q+pred*np.array([16000,96000,12000,96000])
    if demand.sum()<CAPACITY*WINDOW*.5: return 4
    return int(np.argmax(demand/(CAPACITY*WINDOW)+2*urg))

def evaluate(spec,model,policy,guard=True):
    env=Replay(spec,guard=guard); state=env.observe(); done=False
    while not done:
        if policy=='PPO':
            with torch.no_grad(): action=int(model(torch.from_numpy(state))[0].argmax().item())
        elif policy=='heuristic': action=heuristic(env,state)
        else: action=int(policy)
        state,_,done=env.step(action)
    return env.metrics(),env.log

def load_target():
    import pandas as pd
    df=pd.read_csv('ns3_matching_traffic.csv'); pred=pd.read_csv('ns3_traffic_predictions.csv')
    packets=[]
    for t,c,b,d in df[['timestamp','traffic_type','packet_size_bits','deadline_ms']].itertuples(index=False,name=None):
        # Same integer-ms queue resolution as the earlier replay; not exact ns-3 timing.
        packets.append((int(math.floor(t+1e-8)),CLASSES.index(c),int(b),int(d)))
    forecasts={int(t):np.asarray(v,dtype=np.float32) for t,*v in pred[['timestamp_ms',*['predicted_'+s for s in NAMES]]].itertuples(index=False,name=None)}
    if not all(np.isfinite(x).all() for x in forecasts.values()): raise ValueError('Nonfinite forecasts')
    return packets,1000,13000,forecasts,9000

def main():
    parser=argparse.ArgumentParser(); parser.add_argument('--episodes',type=int,default=150); parser.add_argument('--smoke',action='store_true'); args=parser.parse_args()
    torch.manual_seed(42); np.random.seed(42); torch.set_num_threads(1)
    model=ActorCritic(); train(model,1 if args.smoke else args.episodes); model.eval()
    policies={'equal_guarded':(4,True),'fixed_safety_guarded':(0,True),'fixed_perception_guarded':(1,True),'fixed_cooperative_guarded':(2,True),'fixed_mapping_guarded':(3,True),'heuristic_guarded':('heuristic',True),'ppo_guarded':('PPO',True),'ppo_without_guard':('PPO',False),'equal_without_guard':(4,False)}
    cases={f'heldout_{s}':synthetic(s) for s in ([2027] if args.smoke else [2027,2028,2029,2030,2031])}
    if not args.smoke: cases['target_reconstructed']=load_target()
    results={}; target_log=None
    for name,spec in cases.items():
        results[name]={}; print('\nCASE:',name)
        for label,(p,g) in policies.items():
            m,log=evaluate(spec,model,p,g); results[name][label]=m
            print(f'{label:26s} misses={m["miss_rate_percent"]:6.2f}% weighted={m["weighted_misses"]:9.1f} pending={m["pending"]} actions={m["actions"]}',flush=True)
            if name=='target_reconstructed' and label=='ppo_guarded': target_log=log
    if args.smoke: return
    torch.save({'model_state_dict':model.state_dict(),'state_dim':13,'actions':ACTIONS.tolist(),'slices':NAMES,'window_ms':WINDOW,'capacity_bits_per_ms':CAPACITY},'sumo_ppo_v3.pt')
    Path('ppo_v3_results.json').write_text(json.dumps(results,indent=2))
    with open('ns3_ppo_v3_actions.csv','w',newline='') as f:
        w=csv.writer(f); w.writerow(['timestamp_ms','selected_action',*[s+'_requested_share' for s in NAMES],'emergency_guard_ms',*[s+'_effective_share' for s in NAMES]]); w.writerows(target_log)
    print('\nSaved sumo_ppo_v3.pt, ppo_v3_results.json, ns3_ppo_v3_actions.csv')
    print('OFFLINE EVALUATION COMPLETE — not ns-3 measured performance')
if __name__=='__main__': main()
