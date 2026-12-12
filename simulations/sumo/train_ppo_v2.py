import json
import torch
import numpy as np
from collections import defaultdict

from train_sumo_ppo import (
    ActorCritic, Replay, train, evaluate,
    SLICES, ACTIONS, WINDOW
)

torch.manual_seed(42)
np.random.seed(42)
torch.set_num_threads(1)

PROFILES = [
    ("CAM", 16000, 20),
    ("LiDAR", 96000, 50),
    ("CPM", 12000, 10),
    ("HD Map", 96000, 500)
]

OLD_PENALTY = np.array([10, 3, 1, 3, 1])
NEW_PENALTY = np.array([30, 5, 2, 8, 1])


def generate_scenario(seed):

    rng = np.random.default_rng(seed)

    start = 200
    end = 4200

    packets = []
    counts = defaultdict(lambda: np.zeros(4))

    dominant = 0

    for t in range(start, end):

        if (t - start) % 250 == 0:
            dominant = int(rng.integers(0, 4))

        rates = rng.uniform(6, 12, size=4)
        rates[dominant] = rng.uniform(45, 65)

        for s, (name, bits, deadline) in enumerate(PROFILES):

            number = rng.poisson(
                rates[s] * 1000 / bits
            )

            for _ in range(number):

                packets.append(
                    (t, name, bits, deadline)
                )

                counts[(t // WINDOW) * WINDOW][s] += 1

        # Emergency braking bursts
        if dominant == 0 and (t-start) % 50 == 0:

            for _ in range(5):

                packets.append(
                    (t, "EBA", 2000, 3)
                )

                counts[(t // WINDOW) * WINDOW][0] += 1

    # Causal demand estimates using the previous window
    forecasts = {}

    for t in range(start, end, WINDOW):

        forecasts[t] = np.asarray(
            counts[t-WINDOW],
            dtype=np.float32
        )

    return packets, forecasts, start, end


class ImprovedReplay(Replay):

    def step(self, shares):

        before = self.missed.copy()

        state, reward, done = super().step(shares)

        missed = self.missed - before

        extra_penalty = np.dot(
            missed,
            NEW_PENALTY - OLD_PENALTY
        ) / 20.0

        reward -= extra_penalty

        return state, float(reward), done


class VariedEnvironment:

    def __init__(self, seed):

        self.seed = seed
        self.episode = 0

    def reset(self):

        scenario = generate_scenario(
            self.seed + self.episode
        )

        self.episode += 1

        self.env = ImprovedReplay(*scenario)

        return self.env.reset()

    def step(self, shares):

        return self.env.step(shares)

    @property
    def missed(self):

        return self.env.missed

    def metrics(self):

        return self.env.metrics()


print("=" * 55)
print("NEURO-SLICE: IMPROVED PPO TRAINING")
print("=" * 55)

model = ActorCritic(8, 4)

env = VariedEnvironment(seed=42)

train(env, model, episodes=30)

model.eval()

torch.save({
    "model_state_dict": model.state_dict(),
    "actions": ACTIONS.tolist(),
    "slices": SLICES
}, "sumo_ppo_v2.pt")

print("\nImproved PPO model saved")

original = ActorCritic(8, 4)

checkpoint = torch.load(
    "sumo_ppo.pt",
    map_location="cpu",
    weights_only=False
)

original.load_state_dict(
    checkpoint["model_state_dict"]
)

original.eval()

results = {}

for seed in [2027, 2028, 2029]:

    scenario = generate_scenario(seed)

    results[str(seed)] = {
        "original_ppo": evaluate(
            ImprovedReplay(*scenario), original
        ),
        "improved_ppo": evaluate(
            ImprovedReplay(*scenario), model
        ),
        "equal_allocation": evaluate(
            ImprovedReplay(*scenario)
        )
    }

with open("ppo_v2_results.json", "w") as f:
    json.dump(results, f, indent=2)

for seed, result in results.items():

    print("\nTEST SCENARIO:", seed)

    for name, metrics in result.items():

        print(name)
        print("Deadline misses:", metrics["deadline_misses"])
        print("On time:", metrics["delivered_on_time"])
        print("Actions:", metrics.get("boost_action_counts", {}))

print("\nIMPROVED PPO TRAINING COMPLETED")
print("Saved: sumo_ppo_v2.pt")
print("Saved: ppo_v2_results.json")
