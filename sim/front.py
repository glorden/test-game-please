"""M4: the front as a line - a set of edges directly separating the two
states, with per-tick effects (edge-break risk, reduced standing throughput,
a defense/evacuation fuel cost for nearby nodes). M6 adds optional line
*movement*, off by default (World.front_movement_enabled) - see
update_front_line for the three required dampers (inertia, a shift
threshold, and an overextension penalty on the advancing side) before
trusting this to not run away. HYPOTHESES.md has the dedicated long-run
verification this needs before being treated as calibrated.
"""

import random
from collections import deque

from sim.goods import FOOD, FUEL, METAL, RAW
from sim.world import Edge, Node, State, World

EPS = 1e-9
GOODS = (RAW, FUEL, METAL, FOOD)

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


# M6 tunables - a flagged experiment, deliberately conservative. All three
# named dampers from the spec are separate, independent knobs:
#   1. inertia    - FRONT_SHIFT_DECAY_PER_TICK bleeds pressure off every
#                    tick regardless of sign, so a brief supply blip never
#                    adds up to anything.
#   2. threshold  - FRONT_SHIFT_THRESHOLD; pressure must clear this before a
#                    single node changes hands, and resets to 0 on every
#                    shift, so shifts are rate-limited by construction.
#   3. stretched communications of the advancer - FRONT_OVEREXTENSION_PENALTY
#                    shrinks a state's own future pressure gain the more
#                    territory it already holds beyond its starting
#                    allocation, so a winning streak gets progressively
#                    harder to extend, not easier.
# FRONT_SHIFT_PRESSURE_CAP is a hard ceiling on top of all three, as a
# structural (not just empirical) guard against runaway. FRONT_MIN_STATE_SIZE
# is a second, harder rail beyond all three named dampers: a long dedicated
# run (see HYPOTHESES.md) showed the soft dampers alone only *slow* a
# structurally one-sided seed's drift, they don't arrest it over a long
# enough horizon - without a floor it eventually grinds a losing state down
# to nothing, which the sim has no model for (a state ceasing to exist).
#
# Calibration note: these numbers came from measuring actual gap magnitude
# in real runs (typically 0.00-0.06, occasionally up to ~0.25) - the first
# pass used GAP_MIN=0.15/DECAY=0.5/THRESHOLD=20, which looked reasonable on
# paper but turned out to make FRONT_SHIFT_DECAY_PER_TICK alone always
# swallow a whole tick's gain (a single-tick gain near 0.1 immediately wiped
# out by a same-tick decay of 0.5) - pressure could never accumulate across
# ticks at all, so nothing ever shifted even over 1000 ticks. Rescaled an
# order of magnitude down to match observed gap sizes.
FRONT_SHIFT_GAP_MIN = 0.015  # |gap| below this never contributes to pressure
FRONT_SHIFT_RATE = 1.0  # pressure gained per tick per unit of (|gap| - GAP_MIN)
FRONT_SHIFT_DECAY_PER_TICK = 0.01  # pressure lost per tick regardless of sign (damper 1)
FRONT_SHIFT_THRESHOLD = 3.0  # pressure needed to trigger one node flip (damper 2)
FRONT_SHIFT_PRESSURE_CAP = 10.0  # hard ceiling, independent of the above
FRONT_OVEREXTENSION_PENALTY = 0.35  # per node held beyond nodes_per_state (damper 3)
FRONT_MIN_STATE_SIZE = 3  # hard floor: a state's own territory can never be flipped below this
CAPTURED_NODE_DISRUPTION_FRACTION = 0.5  # captured node loses this share of each good's storage


def _state_shortage_fraction(state: State, shortages: set[tuple[int, str]]) -> float:
    total_cells = len(state.node_ids) * len(GOODS)
    if total_cells == 0:
        return 0.0
    node_id_set = set(state.node_ids)
    bad_cells = sum(1 for (nid, _good) in shortages if nid in node_id_set)
    return bad_cells / total_cells


def _pick_front_node_to_flip(world: World, loser: State, winner: State) -> int | None:
    """A front node currently held by `loser` that directly borders
    `winner` - never the capital, losing that is a different, unmodeled
    event (collapse), not "the line moves". Deterministic (lowest node id),
    not RNG-based - a shift is a consequence of sustained pressure, not a
    random event like an edge break, so there's nothing to roll for.

    Also refuses once `loser` is down to FRONT_MIN_STATE_SIZE - the hard
    floor backstopping the softer dampers above (see their comment)."""
    if len(loser.node_ids) <= FRONT_MIN_STATE_SIZE:
        return None
    candidates: set[int] = set()
    for edge_id in world.front_edges:
        edge = world.edges[edge_id]
        a_state = world.nodes[edge.a].state_id
        b_state = world.nodes[edge.b].state_id
        if a_state == loser.id and b_state == winner.id:
            candidates.add(edge.a)
        elif b_state == loser.id and a_state == winner.id:
            candidates.add(edge.b)
    candidates.discard(loser.capital_node)
    return min(candidates) if candidates else None


def _recompute_front_geometry(world: World) -> None:
    for edge in world.edges.values():
        edge.cross_border = world.nodes[edge.a].state_id != world.nodes[edge.b].state_id
    world.front_edges = compute_front_edges(world.edges, world.nodes)
    distances = compute_distance_to_front(world.edges, list(world.nodes.keys()), world.front_edges)
    for node in world.nodes.values():
        node.distance_to_front = distances.get(node.id, -1)


def update_front_line(world: World, shortages: set[tuple[int, str]]) -> dict | None:
    """M6, called once per tick after this tick's shortages are known - a
    no-op unless World.front_movement_enabled and there are exactly two
    states. Returns a small dict describing a flip event, or None on ticks
    where nothing happened (the overwhelming majority, by design)."""
    if not world.front_movement_enabled or len(world.states) != 2:
        return None

    state_a, state_b = sorted(world.states.values(), key=lambda s: s.id)
    gap = _state_shortage_fraction(state_a, shortages) - _state_shortage_fraction(state_b, shortages)
    excess = max(0.0, abs(gap) - FRONT_SHIFT_GAP_MIN)

    if excess <= 0.0:
        signed_gain = 0.0
    else:
        # damper 3: the state that WOULD gain ground here has its gain
        # shrunk by how far it has already overextended beyond its start.
        gaining_state = state_b if gap > 0 else state_a  # gap>0 means A is worse off, B gains
        overextension = max(0, len(gaining_state.node_ids) - world.nodes_per_state)
        penalty = 1.0 / (1.0 + overextension * FRONT_OVEREXTENSION_PENALTY)
        signed_gain = excess * FRONT_SHIFT_RATE * penalty * (1.0 if gap > 0 else -1.0)

    world.front_pressure += signed_gain
    if world.front_pressure > 0:
        world.front_pressure = max(0.0, world.front_pressure - FRONT_SHIFT_DECAY_PER_TICK)
    elif world.front_pressure < 0:
        world.front_pressure = min(0.0, world.front_pressure + FRONT_SHIFT_DECAY_PER_TICK)
    world.front_pressure = max(
        -FRONT_SHIFT_PRESSURE_CAP, min(FRONT_SHIFT_PRESSURE_CAP, world.front_pressure)
    )

    if abs(world.front_pressure) < FRONT_SHIFT_THRESHOLD:
        return None

    # pressure > 0 means A is worse supplied - B is winning ground.
    loser, winner = (state_a, state_b) if world.front_pressure > 0 else (state_b, state_a)
    world.front_pressure = 0.0  # spent - the shift itself is the release of built-up pressure

    candidate = _pick_front_node_to_flip(world, loser, winner)
    if candidate is None:
        return None  # loser has nothing left to give up on the front (e.g. down to its capital)

    node = world.nodes[candidate]
    for good in GOODS:
        node.storage[good] -= node.storage[good] * CAPTURED_NODE_DISRUPTION_FRACTION

    node.state_id = winner.id
    loser.node_ids.remove(candidate)
    winner.node_ids.append(candidate)
    _recompute_front_geometry(world)

    return {"tick": world.tick, "node_id": candidate, "from_state": loser.id, "to_state": winner.id}
