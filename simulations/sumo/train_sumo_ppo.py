"""NEURO-SLICE: preliminary PPO radio-slice replay (not ns-3 or QNX)."""
from pathlib import Path
import sys, json, heapq
from collections import defaultdict
import numpy as np
import pandas as pd
import torch
from torch.distributions import Categorical

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE.parent.parent / 'controller'))
from ppo_agent import ActorCritic

SEED = 42
CAPACITY = 100_000  # bits per ms: shared 100 Mbps test link
WINDOW = 10  # ms per resource decision
CLASSES = ['EBA', 'CAM', 'LiDAR', 'CPM', 'HD Map']
SLICES = ['safety', 'perception', 'cooperative', 'mapping']
MAP = [0, 0, 1, 2, 3]
# Four actions: boost one slice; all slices retain a minimum share.
ACTIONS = np.full((4, 4), 0.15, dtype=np.float64)
np.fill_diagonal(ACTIONS, 0.55)
FIXED = np.full(4, 0.25)

class Replay:
    def __init__(self, packets, forecasts, start, end):
        self.forecasts, self.start, self.end = forecasts, start, end
        self.arrivals = defaultdict(list)
        self.generated = np.zeros(5, dtype=int)
        for j, (t, typ, bits, deadline) in enumerate(packets):
            k = CLASSES.index(typ)
            tick = int(np.ceil(t - 1e-9))
            if start <= t < end:
                self.arrivals[tick].append((t + deadline, j, float(bits), t, k))
                self.generated[k] += 1

    def reset(self):
        self.t = self.start
        self.q = [[] for _ in SLICES]
        self.delivered = np.zeros(5, dtype=int)
        self.missed = np.zeros(5, dtype=int)
        self.latencies = []
        return self.state()

    def state(self):
        queues = [sum(p[2] for p in q) for q in self.q]
        pred = self.forecasts.get(self.t, np.zeros(4))
        # Log-scaled backlog (bits) and predicted packet counts.
        return np.asarray([*np.log1p(np.asarray(queues)/1000),
                           *np.log1p(np.maximum(pred, 0))], dtype=np.float32)

    def step(self, shares):
        before_d, before_m = self.delivered.copy(), self.missed.copy()
        for t in range(self.t, min(self.t + WINDOW, self.end)):
            for p in self.arrivals.get(t, []):
                heapq.heappush(self.q[MAP[p[4]]], p)
            for i, q in enumerate(self.q):
                # Drop packets that can no longer finish before their deadline.
                while q and q[0][0] <= t:
                    self.missed[heapq.heappop(q)[4]] += 1
                budget = CAPACITY * shares[i]
                elapsed = 0.0
                rate = budget
                while q and budget > 1e-8:
                    deadline, j, bits, arrival, k = heapq.heappop(q)
                    available = max(0.0, min(budget, (deadline-t-elapsed)*rate))
                    used = min(bits, available)
                    budget -= used
                    elapsed += used / rate
                    if used >= bits - 1e-8:
                        self.delivered[k] += 1
                        self.latencies.append(t + elapsed - arrival)
                    elif deadline <= t + elapsed + 1e-8:
                        self.missed[k] += 1
                    else:
                        heapq.heappush(q, (deadline, j, bits-used, arrival, k))
                        break
                while q and q[0][0] <= t + 1:
                    self.missed[heapq.heappop(q)[4]] += 1
        self.t = min(self.t + WINDOW, self.end)
        d, m = self.delivered-before_d, self.missed-before_m
        penalty = np.array([10, 3, 1, 3, 1])
        reward = (d.sum() - np.dot(m, penalty)) / 20.0
        reward -= 0.01 * sum(len(q) for q in self.q)
        return self.state(), float(reward), self.t >= self.end

    def metrics(self):
        pending = self.generated-self.delivered-self.missed
        assert np.all(pending >= 0)
        resolved = int((self.delivered+self.missed).sum())
        return {'generated': int(self.generated.sum()),
                'delivered_on_time': int(self.delivered.sum()),
                'deadline_misses': int(self.missed.sum()),
                'pending_at_end': int(pending.sum()),
                'miss_percent_resolved': float(100*self.missed.sum()/resolved) if resolved else None,
                'mean_on_time_radio_latency_ms': float(np.mean(self.latencies)) if self.latencies else None,
                'by_class': {c: {'generated': int(self.generated[i]), 'delivered': int(self.delivered[i]),
                                 'missed': int(self.missed[i]), 'pending': int(pending[i])}
                             for i,c in enumerate(CLASSES)}}

def train(env, model, episodes=3):
    opt = torch.optim.Adam(model.parameters(), lr=3e-4)
    initial = [p.detach().clone() for p in model.parameters()]
    for ep in range(episodes):
        state = env.reset()
        done, total = False, 0.0
        while not done:
            xs, acts, logs, vals, rewards, ends = [], [], [], [], [], []
            for _ in range(256):
                with torch.no_grad():
                    logits, value = model(torch.tensor(state).unsqueeze(0))
                    dist = Categorical(logits=logits)
                    action = dist.sample()
                xs.append(state); acts.append(action.item()); logs.append(dist.log_prob(action).item())
                vals.append(value.item())
                state, reward, done = env.step(ACTIONS[action.item()])
                rewards.append(reward); ends.append(done); total += reward
                if done: break
            with torch.no_grad():
                bootstrap = 0.0 if done else model(torch.tensor(state).unsqueeze(0))[1].item()
            adv = np.zeros(len(rewards), dtype=np.float32)
            gae = 0.0
            for i in reversed(range(len(rewards))):
                next_v = vals[i+1] if i+1 < len(vals) else bootstrap
                mask = 1-float(ends[i])
                gae = rewards[i]+0.99*next_v*mask-vals[i]+0.99*0.95*mask*gae
                adv[i] = gae
            x = torch.tensor(np.asarray(xs)); a = torch.tensor(acts)
            old = torch.tensor(logs); target = torch.tensor(adv+np.asarray(vals), dtype=torch.float32)
            advantage = torch.tensor((adv-adv.mean())/(adv.std()+1e-8))
            for _ in range(4):
                for idx in torch.randperm(len(xs)).split(64):
                    logits, value = model(x[idx]); dist = Categorical(logits=logits)
                    ratio = (dist.log_prob(a[idx])-old[idx]).exp()
                    policy = -torch.minimum(ratio*advantage[idx], ratio.clamp(.8,1.2)*advantage[idx]).mean()
                    loss = policy + .5*(value.squeeze(-1)-target[idx]).square().mean() - .01*dist.entropy().mean()
                    opt.zero_grad(); loss.backward()
                    torch.nn.utils.clip_grad_norm_(model.parameters(), .5); opt.step()
        print(f'Episode {ep+1}/{episodes}: reward={total:.2f}, misses={env.missed.sum()}', flush=True)
    change = sum((p.detach()-q).abs().sum().item() for p,q in zip(model.parameters(),initial))
    assert change > 0, 'No PPO weights changed'
    return change

def evaluate(env, model=None):
    state = env.reset(); done = False
    actions = np.zeros(4, dtype=int)
    while not done:
        if model is None:
            shares = FIXED
        else:
            with torch.no_grad():
                a = int(model(torch.tensor(state).unsqueeze(0))[0].argmax(-1).item())
            shares = ACTIONS[a]; actions[a] += 1
        state, _, done = env.step(shares)
    result = env.metrics()
    if model is not None: result['boost_action_counts'] = dict(zip(SLICES, map(int, actions)))
    return result

def main():
    torch.manual_seed(SEED); np.random.seed(SEED); torch.set_num_threads(1)
    df = pd.read_csv(BASE/'sumo_v2x_traffic.csv', dtype={'event_id':'string'})
    pred = pd.read_csv(BASE/'traffic_predictions.csv')
    cols = ['predicted_'+s for s in SLICES]
    forecasts = {int(t): np.asarray(p, dtype=np.float32) for t,*p in pred[['timestamp_ms',*cols]].itertuples(index=False,name=None)}
    packets = list(df[['timestamp','traffic_type','packet_size_bits','deadline_ms']].itertuples(index=False,name=None))
    n = int(df.timestamp.max()//WINDOW)+1
    train_end = int(n*.70)*WINDOW
    test_start = int(n*.85)*WINDOW
    # Last forecast needs five future windows in original bridge.
    test_end = min(n*WINDOW, max(forecasts)+WINDOW)
    print('NEURO-SLICE: PPO RADIO-SLICE REPLAY', flush=True)
    print(f'Train: 200 to {train_end} ms; test: {test_start} to {test_end} ms')
    model = ActorCritic(8,4)
    change = train(Replay(packets, forecasts, 200, train_end), model)
    env = Replay(packets, forecasts, test_start, test_end)
    result = {'capacity_mbps':100, 'decision_window_ms':WINDOW, 'weight_change_l1':change,
              'train_range_ms':[200,train_end], 'test_range_ms':[test_start,test_end],
              'ppo':evaluate(env,model), 'equal_allocation':evaluate(env)}
    torch.save({'model_state_dict':model.state_dict(), 'actions':ACTIONS.tolist(), 'slices':SLICES}, BASE/'sumo_ppo.pt')
    (BASE/'sumo_ppo_results.json').write_text(json.dumps(result,indent=2))
    print(json.dumps(result,indent=2))
    print('PPO TRAINING AND REPLAY COMPLETED')

if __name__ == '__main__':
    main()
