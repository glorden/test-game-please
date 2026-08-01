import threading

from sim.generate import SimParams, generate_world
from sim.policy import PlayerPolicy
from sim.tick import advance_tick
from web.scoring import update_score


class GameSession:
    def __init__(self, seed: int, node_id: int):
        self.lock = threading.Lock()
        self.params = SimParams(seed=seed)
        self.world = generate_world(self.params)
        self.node_id = node_id
        self.policy = PlayerPolicy(node_id=node_id)
        self.history: list[dict] = []
        self.score = 0
        self.streak = 0
        self.best_streak = 0
        self.paused = True
        self.speed = 1

    def step(self) -> None:
        with self.lock:
            self._step_locked()

    def _step_locked(self) -> None:
        # caller must already hold self.lock
        snap = advance_tick(self.world, self.policy)
        self.history.append(snap)
        health = update_score(self, self.world, snap, self.node_id)
        active = {good for (node_id, good) in snap["shortages"] if node_id == self.node_id}
        self.policy.rush &= active
        self.last_health = health
