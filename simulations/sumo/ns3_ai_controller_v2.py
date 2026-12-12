import torch
import numpy as np
import pandas as pd
from collections import Counter
from train_sumo_ppo import ActorCritic, Replay, SLICES, ACTIONS, WINDOW

torch.set_num_threads(1)

df = pd.read_csv("ns3_matching_traffic.csv")
pred = pd.read_csv("ns3_traffic_predictions.csv")

cols = ["predicted_" + s for s in SLICES]

forecasts = {
    int(t): np.asarray(p, dtype=np.float32)
    for t, *p in pred[["timestamp_ms", *cols]]
    .itertuples(index=False, name=None)
}

packets = list(
    df[["timestamp", "traffic_type",
        "packet_size_bits", "deadline_ms"]]
    .itertuples(index=False, name=None)
)

checkpoint = torch.load(
    "sumo_ppo_v2.pt",
    map_location="cpu",
    weights_only=False
)

model = ActorCritic(8, 4)
model.load_state_dict(checkpoint["model_state_dict"])
model.eval()

start = 1000
end = min(13000, max(forecasts) + WINDOW)

env = Replay(packets, forecasts, start, end)

state = env.reset()
done = False
records = []
counts = Counter()

while not done:
    timestamp = env.t

    with torch.no_grad():
        logits = model(
            torch.tensor(state).unsqueeze(0)
        )[0]

        action = int(logits.argmax(-1).item())

    shares = ACTIONS[action]
    counts[SLICES[action]] += 1

    records.append({
        "timestamp_ms": timestamp,
        "selected_slice": SLICES[action],
        "safety_share": shares[0],
        "perception_share": shares[1],
        "cooperative_share": shares[2],
        "mapping_share": shares[3]
    })

    state, reward, done = env.step(shares)

output = pd.DataFrame(records)
output.to_csv("ns3_ppo_v2_actions.csv", index=False)

print("=" * 50)
print("NEURO-SLICE AI CONTROLLER")
print("=" * 50)
print("Transformer predictions loaded")
print("Trained PPO model loaded")
print("Total decisions:", len(output))

print("\nRESOURCE BOOST COUNTS")
for s in SLICES:
    print(s, ":", counts[s])

print("\nSample allocation decisions:")
print(output.head(10).to_string(index=False))

print("\nSaved: ns3_ppo_v2_actions.csv")
print("AI DECISION GENERATION COMPLETED")

