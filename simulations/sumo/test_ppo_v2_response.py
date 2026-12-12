import torch
import numpy as np
from train_sumo_ppo import ActorCritic, SLICES, ACTIONS

model = ActorCritic(8, 4)

checkpoint = torch.load(
    "sumo_ppo_v2.pt",
    map_location="cpu",
    weights_only=False
)

model.load_state_dict(checkpoint["model_state_dict"])
model.eval()

scenarios = {
    "Normal traffic": ([10000]*4, [5]*4),
    "Safety congestion": ([500000,1000,1000,1000], [50,1,1,1]),
    "Perception congestion": ([1000,500000,1000,1000], [1,50,1,1]),
    "Cooperative congestion": ([1000,1000,500000,1000], [1,1,50,1]),
    "Mapping congestion": ([1000,1000,1000,500000], [1,1,1,50]),
    "Empty network": ([0]*4, [0]*4)
}

for name, (queues, pred) in scenarios.items():

    state = np.asarray([
        *np.log1p(np.asarray(queues)/1000),
        *np.log1p(np.maximum(pred,0))
    ], dtype=np.float32)

    with torch.no_grad():
        logits = model(torch.tensor(state).unsqueeze(0))[0]
        probabilities = torch.softmax(logits, dim=-1)
        action = int(logits.argmax(-1).item())

    print("\nScenario:", name)
    print("Selected slice:", SLICES[action])
    print("Allocation:", ACTIONS[action])
    print("Probabilities:", probabilities.numpy().round(4))

print("\nPPO RESPONSIVENESS TEST COMPLETED")

