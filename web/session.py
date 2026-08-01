import threading
import time
import traceback

from sim.generate import SimParams, generate_world
from sim.policy import PlayerPolicy
from sim.tick import advance_tick
from web.scoring import crisis_level, update_score

BASE_TICK_INTERVAL = 1.0  # seconds per tick at speed=1

_DISPATCH_PUBLIC_FIELDS = ("good", "qty", "origin", "destination", "transit_time")


class GameSession:
    def __init__(self, seed: int, node_id: int):
        self.lock = threading.Lock()
        self.params = SimParams(seed=seed)
        self.world = generate_world(self.params)
        self.node_id = node_id
        self.policy = PlayerPolicy(node_id=node_id)
        self.history: list[dict] = []
        self.node_storage_history: list[dict] = []
        self.health_history: list[int] = []
        self.score = 0
        self.streak = 0
        self.best_streak = 0
        self.paused = True
        self.speed = 1
        self.last_health = 100
        self.hoard_toggle_counts: dict[str, int] = {}
        self.rush_toggle_counts: dict[str, int] = {}
        self.priority_change_count = 0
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
        self.node_storage_history.append(dict(self.world.nodes[self.node_id].storage))
        self.health_history.append(health)

    def set_paused(self, paused: bool) -> None:
        with self.lock:
            self.paused = paused

    def set_speed(self, speed: int) -> None:
        with self.lock:
            self.speed = speed

    def set_policy_hoard(self, good: str, hoard: bool) -> None:
        with self.lock:
            (self.policy.hoard.add if hoard else self.policy.hoard.discard)(good)
            self.hoard_toggle_counts[good] = self.hoard_toggle_counts.get(good, 0) + 1

    def set_policy_rush(self, good: str, rush: bool) -> None:
        with self.lock:
            (self.policy.rush.add if rush else self.policy.rush.discard)(good)
            self.rush_toggle_counts[good] = self.rush_toggle_counts.get(good, 0) + 1

    def set_enterprise_priority(self, ordered_ids: list[int]) -> None:
        with self.lock:
            node = self.world.nodes[self.node_id]
            if sorted(ordered_ids) != sorted(node.enterprise_ids):
                raise ValueError("priority must be a permutation of this node's enterprises")
            self.policy.enterprise_priority = ordered_ids
            self.priority_change_count += 1

    def snapshot_for_api(self) -> dict:
        with self.lock:
            world = self.world
            node = world.nodes[self.node_id]
            last = self.history[-1] if self.history else None
            shortages_all = last["shortages"] if last else set()
            surpluses_all = last["surpluses"] if last else set()
            unmet_all = last["unmet"] if last else {}

            enterprises = [
                {
                    "id": eid,
                    "kind": world.enterprises[eid].kind,
                    "capacity": world.enterprises[eid].capacity,
                }
                for eid in node.enterprise_ids
            ]

            neighbors = []
            for edge in sorted(world.edges.values(), key=lambda e: e.id):
                if edge.a == self.node_id:
                    neighbor_id = edge.b
                elif edge.b == self.node_id:
                    neighbor_id = edge.a
                else:
                    continue
                n = world.nodes[neighbor_id]
                neighbors.append(
                    {
                        "id": n.id,
                        "name": n.name,
                        "state_id": n.state_id,
                        "cross_border": edge.cross_border,
                        "transit_time": edge.transit_time,
                        "storage": dict(n.storage),
                        "shortages": sorted(g for (nid, g) in shortages_all if nid == neighbor_id),
                        "surpluses": sorted(g for (nid, g) in surpluses_all if nid == neighbor_id),
                    }
                )
            neighbors.sort(key=lambda n: n["id"])

            recent_dispatches = []
            if last:
                for d in last["dispatches"]:
                    if d["origin"] != self.node_id and d["destination"] != self.node_id:
                        continue
                    entry = {k: d[k] for k in _DISPATCH_PUBLIC_FIELDS}
                    entry["direction"] = "outgoing" if d["origin"] == self.node_id else "incoming"
                    recent_dispatches.append(entry)

            return {
                "tick": world.tick,
                "paused": self.paused,
                "speed": self.speed,
                "score": self.score,
                "streak": self.streak,
                "best_streak": self.best_streak,
                "health": self.last_health,
                "crisis_level": crisis_level(self.last_health),
                "player_node": {
                    "id": node.id,
                    "name": node.name,
                    "state_id": node.state_id,
                    "population": node.population,
                    "storage": dict(node.storage),
                    "storage_cap": node.storage_cap,
                    "shortages": sorted(g for (nid, g) in shortages_all if nid == self.node_id),
                    "surpluses": sorted(g for (nid, g) in surpluses_all if nid == self.node_id),
                    "unmet": {g: amt for (nid, g), amt in unmet_all.items() if nid == self.node_id},
                    "enterprises": enterprises,
                    "policy": {
                        "hoard": sorted(self.policy.hoard),
                        "rush": sorted(self.policy.rush),
                        "enterprise_priority": self.policy.enterprise_priority,
                    },
                },
                "neighbors": neighbors,
                "recent_dispatches": recent_dispatches,
            }
