"""M4: the front as a static line - a set of edges directly separating the
two states. Line movement (M6) is not implemented here; this module only
computes the (fixed-for-the-run) line and applies its effects each tick:
elevated edge-break risk, reduced standing throughput, and an extra
defense/evacuation fuel cost for nodes close to it.
"""

import random
from collections import deque

from sim.goods import FUEL
from sim.world import Edge, Node, World

EPS = 1e-9

# Standing throughput multiplier applied to current_capacity, by
# distance_to_front (0 = the front edge itself). Distances beyond the last
# key get no reduction (multiplier 1.0).
FRONT_THROUGHPUT_MULTIPLIER = {0: 0.5, 1: 0.75, 2: 0.9}

# Per-tick probability of a *new* break starting on an edge, by the lower of
# its two endpoints' distance_to_front. Distances beyond the last key never
# break from front proximity.
FRONT_BREAK_CHANCE = {0: 0.04, 1: 0.015}
FRONT_BREAK_DURATION_RANGE = (3, 8)  # ticks
FRONT_BREAK_CAPACITY_FRACTION = 0.05  # residual throughput while broken, not literal zero

FRONT_DEFENSE_RADIUS = 1  # hops within which nodes pay the extra cost below
FRONT_DEFENSE_FUEL_COST = 2.0  # extra fuel/tick per node within FRONT_DEFENSE_RADIUS


def compute_front_edges(edges: dict[int, Edge], nodes_by_id: dict[int, Node]) -> list[int]:
    """Front = cross-border edges connecting two actual states - a border
    edge touching neutral territory (state_id None on either end) isn't a
    front between the two belligerents, so it's excluded."""
    front = []
    for edge in edges.values():
        if not edge.cross_border:
            continue
        if nodes_by_id[edge.a].state_id is None or nodes_by_id[edge.b].state_id is None:
            continue
        front.append(edge.id)
    return sorted(front)


def compute_distance_to_front(
    edges: dict[int, Edge], node_ids: list[int], front_edges: list[int]
) -> dict[int, int]:
    """BFS in edge-hops from the nearest front edge's endpoints - distance is
    computed, never assigned by hand, per the spec."""
    adjacency: dict[int, list[int]] = {nid: [] for nid in node_ids}
    for edge in edges.values():
        adjacency[edge.a].append(edge.b)
        adjacency[edge.b].append(edge.a)

    front_node_ids: set[int] = set()
    for edge_id in front_edges:
        edge = edges[edge_id]
        front_node_ids.add(edge.a)
        front_node_ids.add(edge.b)

    dist: dict[int, int] = {nid: 0 for nid in front_node_ids}
    queue = deque(front_node_ids)
    while queue:
        node_id = queue.popleft()
        for neighbor in adjacency[node_id]:
            if neighbor not in dist:
                dist[neighbor] = dist[node_id] + 1
                queue.append(neighbor)
    return dist


def apply_front_effects(world: World) -> dict[tuple[int, str], float]:
    """Called once per tick, before logistics reads current_capacity. Resets
    each edge's current_capacity from base_capacity + front proximity/break
    state, and charges front-adjacent nodes their defense/evacuation cost.
    Returns unmet fuel demand from that cost, same shape as the rest of
    tick.py's unmet dicts, so the caller can fold it in."""
    unmet: dict[tuple[int, str], float] = {}
    # String-seeded (not int-tuple-seeded) so this is reproducible byte-for-byte
    # across independent processes, same discipline as the rest of the engine
    # (see HYPOTHESES.md's M6 journal entry on set-iteration-order pitfalls).
    rng = random.Random(f"front-{world.seed}-{world.tick}")

    for edge in world.edges.values():
        dist = min(world.nodes[edge.a].distance_to_front, world.nodes[edge.b].distance_to_front)

        if edge.broken_ticks_remaining > 0:
            edge.broken_ticks_remaining -= 1
            edge.current_capacity = edge.base_capacity * FRONT_BREAK_CAPACITY_FRACTION
            continue

        edge.current_capacity = edge.base_capacity * FRONT_THROUGHPUT_MULTIPLIER.get(dist, 1.0)

        break_chance = FRONT_BREAK_CHANCE.get(dist, 0.0)
        if break_chance > 0.0 and rng.random() < break_chance:
            edge.broken_ticks_remaining = rng.randint(*FRONT_BREAK_DURATION_RANGE)
            edge.current_capacity = edge.base_capacity * FRONT_BREAK_CAPACITY_FRACTION

    for node in world.nodes.values():
        if node.distance_to_front < 0 or node.distance_to_front > FRONT_DEFENSE_RADIUS:
            continue
        paid = min(FRONT_DEFENSE_FUEL_COST, node.storage[FUEL])
        node.storage[FUEL] -= paid
        shortfall = FRONT_DEFENSE_FUEL_COST - paid
        if shortfall > EPS:
            key = (node.id, FUEL)
            unmet[key] = unmet.get(key, 0.0) + shortfall

    return unmet
