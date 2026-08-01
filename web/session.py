import threading
import time
import traceback

from sim.generate import SimParams, generate_world
from sim.policy import PlayerPolicy
from sim.tick import advance_tick
from web.scoring import update_score

BASE_TICK_INTERVAL = 1.0  # seconds per tick at speed=1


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
        self._stop = False
        self._thread = threading.Thread(target=self._run_loop, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop = True

    def _run_loop(self) -> None:
        while not self._stop:
            with self.lock:
                paused, speed = self.paused, self.speed
            if not paused:
                try:
                    # Locked step() on purpose, not _step_locked() directly:
                    # an HTTP handler thread can be mutating self.policy at
                    # the same moment this loop wants to advance the tick,
                    # so ticking without the lock would be a real data race.
                    self.step()
                except Exception:
                    traceback.print_exc()
                    with self.lock:
                        self.paused = True
            time.sleep(BASE_TICK_INTERVAL / speed if not paused else 0.1)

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

    def set_paused(self, paused: bool) -> None:
        with self.lock:
            self.paused = paused

    def set_speed(self, speed: int) -> None:
        with self.lock:
            self.speed = speed

    def set_policy_hoard(self, good: str, hoard: bool) -> None:
        with self.lock:
            (self.policy.hoard.add if hoard else self.policy.hoard.discard)(good)

    def set_policy_rush(self, good: str, rush: bool) -> None:
        with self.lock:
            (self.policy.rush.add if rush else self.policy.rush.discard)(good)

    def set_enterprise_priority(self, ordered_ids: list[int]) -> None:
        with self.lock:
            node = self.world.nodes[self.node_id]
            if sorted(ordered_ids) != sorted(node.enterprise_ids):
                raise ValueError("priority must be a permutation of this node's enterprises")
            self.policy.enterprise_priority = ordered_ids
