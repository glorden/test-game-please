import math
import random
from collections import deque
from dataclasses import dataclass

from sim.front import compute_distance_to_front, compute_front_edges
from sim.goods import FOOD, FOOD_PER_CAPITA, FUEL, METAL, RAW, RECIPES
from sim.world import Edge, Enterprise, Node, State, World

ENTERPRISE_KINDS = ["mine", "refinery", "metallurgy", "farm"]

# M1: (tier_name, selection_weight, population_range) - order-of-magnitude spread
# (large ~20x small), not a percent-level variation, so raw materials end up
# physically apart from the industry that needs them (see KIND_TIERS below).
POPULATION_TIERS = (
    ("large", 0.15, (12_000, 30_000)),
    ("medium", 0.30, (2_500, 6_000)),
    ("small", 0.55, (300, 1_200)),
)

# M1: mine/farm (raw extraction) only on small nodes, refinery/metallurgy
# (processing) only on large/medium - a node can never host both sides, so no
# node can be self-sufficient across the full raw->fuel/metal chain.
KIND_TIERS = {
    "mine": ("small",),
    "farm": ("small",),
    "refinery": ("large", "medium"),
    "metallurgy": ("large", "medium"),
}


@dataclass
class SimParams:
    seed: int = 1
    ticks: int = 200
    n_nodes: int = 20
    n_edges: int = 30
    nodes_per_state: int = 9
    n_neutral: int = 2
    n_enterprises_per_kind: int = 11
    # Post-M1 fix: raw/fuel/metal demand scales with enterprise count (fixed
    # above), but food demand scales with population - and M1 raised the
    # population ceiling a lot (large tier up to 30,000, was 5,000) without
    # touching farm count, so total food capacity fell below total demand on
    # 10/12 seeds (mean ratio 0.74, some as low as 0.38). Farm count is
    # derived from total world population instead, with the same margin the
    # other three goods already have from their own fixed counts. See
    # HYPOTHESES.md's "После Этапа 3" section for the numbers this replaces.
    food_capacity_margin: float = 1.3
    storage_cap: float = 1000.0
    initial_stock_fraction: float = 0.2
    # M1 mitigation: small nodes host mine/farm but no local fuel production
    # (refinery is large/medium-only), so they start with a bigger fuel
    # reserve than the flat 20% - otherwise mines idle from unpaid upkeep
    # (mine has no recipe inputs at all) before the trade network can supply
    # them, stalling the whole raw->fuel chain at the source. See HYPOTHESES.md.
    small_tier_initial_fuel_fraction: float = 0.6
    population_tiers: tuple[tuple[str, float, tuple[int, int]], ...] = POPULATION_TIERS
    hub_tier: str = "large"  # M2: which population_tiers name gets duplicate hub-to-hub edges
    # M2: edge capacity = edge_capacity_min + edge_capacity_per_capita * avg(endpoint
    # populations), times a random jitter - roads between big cities are thicker.
    edge_capacity_min: float = 10.0
    edge_capacity_per_capita: float = 0.012
    edge_capacity_jitter: tuple[float, float] = (0.85, 1.15)
    edge_transit_time_range: tuple[int, int] = (1, 4)
    state_names: tuple[str, str] = ("State A", "State B")
    # M6: front-line movement is off by default - with this False, sim/tick.py's
    # call into update_front_line is a no-op and behavior is bit-identical to M5.
    front_movement_enabled: bool = False


def generate_world(params: SimParams) -> World:
    rng = random.Random(params.seed)

    nodes, node_tiers = _generate_nodes(params, rng)
    nodes_by_id = {n.id: n for n in nodes}
    edges = _generate_edges(params, rng, nodes_by_id, node_tiers)
    states = _assign_states(params, rng, nodes, edges)

    _set_cross_border(edges, nodes_by_id)

    edges_by_id = {e.id: e for e in edges}
    front_edges = compute_front_edges(edges_by_id, nodes_by_id)
    distance_to_front = compute_distance_to_front(edges_by_id, list(nodes_by_id.keys()), front_edges)
    for node in nodes:
        node.distance_to_front = distance_to_front.get(node.id, -1)

    enterprises = _place_enterprises(params, rng, nodes, states, node_tiers)

    return World(
        tick=0,
        seed=params.seed,
        nodes=nodes_by_id,
        edges=edges_by_id,
        enterprises={e.id: e for e in enterprises},
        states={s.id: s for s in states},
        cargo={},
        next_cargo_id=0,
        front_edges=front_edges,
        nodes_per_state=params.nodes_per_state,
        front_movement_enabled=params.front_movement_enabled,
        front_pressure=0.0,
    )


def _generate_nodes(params: SimParams, rng: random.Random) -> tuple[list[Node], dict[int, str]]:
    tier_names = [name for name, _, _ in params.population_tiers]
    tier_weights = [weight for _, weight, _ in params.population_tiers]
    tier_ranges = {name: pop_range for name, _, pop_range in params.population_tiers}

    nodes = []
    node_tiers: dict[int, str] = {}
    for i in range(params.n_nodes):
        tier = rng.choices(tier_names, weights=tier_weights, k=1)[0]
        population = rng.randint(*tier_ranges[tier])
        node_tiers[i] = tier
        storage = {
            good: params.storage_cap * params.initial_stock_fraction
            for good in (RAW, FUEL, METAL, FOOD)
        }
        if tier == "small":
            storage[FUEL] = params.storage_cap * params.small_tier_initial_fuel_fraction
        nodes.append(
            Node(
                id=i,
                name=f"Node-{i:02d}",
                state_id=None,
                population=population,
                storage=storage,
                storage_cap=params.storage_cap,
                enterprise_ids=[],
            )
        )
    return nodes, node_tiers


def _spanning_tree_pairs(node_ids: list[int], rng: random.Random) -> list[tuple[int, int]]:
    order = list(node_ids)
    rng.shuffle(order)
    included = [order[0]]
    pairs = []
    for node_id in order[1:]:
        other = rng.choice(included)
        pairs.append((node_id, other))
        included.append(node_id)
    return pairs


def _generate_edge_topology(
    params: SimParams,
    rng: random.Random,
    nodes_by_id: dict[int, Node],
    node_tiers: dict[int, str],
) -> list[tuple[int, int]]:
    node_ids = list(range(params.n_nodes))
    tree_pairs = _spanning_tree_pairs(node_ids, rng)
    seen = {frozenset(pair) for pair in tree_pairs}
    edge_pairs = list(tree_pairs)

    # M2: node degree grows with population - extra edges (beyond the spanning
    # tree, which only guarantees connectivity) are drawn with probability
    # weighted by the endpoints' combined population, so large nodes end up
    # as hubs instead of every node having a uniformly random degree.
    candidates = [(a, b) for a in node_ids for b in node_ids if a < b]
    weights = [
        nodes_by_id[a].population + nodes_by_id[b].population for a, b in candidates
    ]
    while len(edge_pairs) < params.n_edges and candidates:
        idx = rng.choices(range(len(candidates)), weights=weights, k=1)[0]
        a, b = candidates.pop(idx)
        weights.pop(idx)
        key = frozenset((a, b))
        if key in seen:
            continue
        seen.add(key)
        edge_pairs.append((a, b))

    if len(edge_pairs) < params.n_edges:
        raise ValueError(
            f"only {len(edge_pairs)} distinct node pairs available, need {params.n_edges}"
        )

    # M2: explicit exception - hubs get a duplicate direct link (trunk +
    # bypass) for every hub pair the process above already connected. Small
    # nodes stay on a single edge; that's intentional, not an oversight.
    hub_ids = [nid for nid, tier in node_tiers.items() if tier == params.hub_tier]
    for i, a in enumerate(hub_ids):
        for b in hub_ids[i + 1 :]:
            if frozenset((a, b)) in seen:
                edge_pairs.append((a, b))

    return edge_pairs


def _generate_edges(
    params: SimParams,
    rng: random.Random,
    nodes_by_id: dict[int, Node],
    node_tiers: dict[int, str],
) -> list[Edge]:
    edge_pairs = _generate_edge_topology(params, rng, nodes_by_id, node_tiers)
    edges = []
    for i, (a, b) in enumerate(edge_pairs):
        avg_pop = (nodes_by_id[a].population + nodes_by_id[b].population) / 2
        base = params.edge_capacity_min + params.edge_capacity_per_capita * avg_pop
        capacity = base * rng.uniform(*params.edge_capacity_jitter)
        edges.append(
            Edge(
                id=i,
                a=a,
                b=b,
                base_capacity=capacity,
                current_capacity=capacity,
                transit_time=rng.randint(*params.edge_transit_time_range),
                cross_border=False,  # filled in once states are assigned
            )
        )
    return edges


def _bfs_distances(adjacency: dict[int, list[int]], sources: list[int]) -> dict[int, int]:
    dist = {s: 0 for s in sources}
    queue = deque(sources)
    while queue:
        node_id = queue.popleft()
        for neighbor in adjacency[node_id]:
            if neighbor not in dist:
                dist[neighbor] = dist[node_id] + 1
                queue.append(neighbor)
    return dist


def _assign_states(
    params: SimParams, rng: random.Random, nodes: list[Node], edges: list[Edge]
) -> list[State]:
    # M4 follow-up: states are grown as graph-contiguous regions (not a
    # random shuffle+chunk) so the border between them is an actual line,
    # not a checkerboard scattered across the whole map - see HYPOTHESES.md's
    # M4 finding on distance_to_front never exceeding 2 hops under the old
    # (spatially unaware) assignment.
    adjacency: dict[int, list[int]] = {n.id: [] for n in nodes}
    for edge in edges:
        adjacency[edge.a].append(edge.b)
        adjacency[edge.b].append(edge.a)

    available = {n.id for n in nodes}

    # Seeds are chosen as far apart (in hops) as possible, then all regions
    # grow one node per round in lockstep - not one state greedily finishing
    # first - so they expand into contested territory evenly instead of the
    # first state claiming the best-connected core and leaving the rest
    # fragmented leftovers for the next one.
    starts: list[int] = [rng.choice(sorted(available))]
    for _ in range(len(params.state_names) - 1):
        dist_from_starts = _bfs_distances(adjacency, starts)
        remaining = sorted(nid for nid in available if nid not in starts)
        farthest = max(dist_from_starts.get(nid, -1) for nid in remaining)
        candidates = [nid for nid in remaining if dist_from_starts.get(nid, -1) == farthest]
        starts.append(rng.choice(candidates))

    regions: dict[int, list[int]] = {i: [start] for i, start in enumerate(starts)}
    boundaries: dict[int, set[int]] = {i: set() for i in range(len(starts))}
    for i, start in enumerate(starts):
        available.discard(start)
        boundaries[i] = {n for n in adjacency[start] if n in available}

    target = params.nodes_per_state
    while available and any(len(regions[i]) < target for i in regions):
        for i in range(len(starts)):
            if len(regions[i]) >= target or not available:
                continue
            boundary = boundaries[i] & available
            if boundary:
                next_node = rng.choice(sorted(boundary))
            else:
                # Boundary exhausted (hemmed in by the other state) - jump to
                # the closest still-available node by hop count from the
                # whole region, rather than a uniformly random one, so the
                # region stays as compact as the graph allows instead of
                # scattering. Its own neighbors then rejoin the boundary next
                # round, which tends to reconnect the region from there.
                region_dist = _bfs_distances(adjacency, regions[i])
                next_node = min(
                    available, key=lambda nid: (region_dist.get(nid, float("inf")), nid)
                )
            regions[i].append(next_node)
            available.discard(next_node)
            for b in boundaries.values():
                b.discard(next_node)
            boundaries[i].update(n for n in adjacency[next_node] if n in available)

    states = []
    for state_id, name in enumerate(params.state_names):
        region = regions[state_id]
        states.append(State(id=state_id, name=name, capital_node=region[0], node_ids=region))

    nodes_by_id = {n.id: n for n in nodes}
    for state in states:
        for node_id in state.node_ids:
            nodes_by_id[node_id].state_id = state.id
    # remaining `available` nodes stay state_id=None (neutral)
    return states


def _set_cross_border(edges: list[Edge], nodes_by_id: dict[int, Node]) -> None:
    for edge in edges:
        edge.cross_border = nodes_by_id[edge.a].state_id != nodes_by_id[edge.b].state_id


def _place_enterprises(
    params: SimParams,
    rng: random.Random,
    nodes: list[Node],
    states: list[State],
    node_tiers: dict[int, str],
) -> list[Enterprise]:
    nodes_by_id = {n.id: n for n in nodes}
    node_ids = [n.id for n in nodes]

    def _eligible(candidates: list[int], kind: str) -> list[int]:
        allowed_tiers = KIND_TIERS[kind]
        pool = [nid for nid in candidates if node_tiers[nid] in allowed_tiers]
        # Falls back to the full candidate list if a state happens to have no
        # node of the required tier - rare (per-state tier draws are random),
        # but a kind must never become unplaceable.
        return pool or candidates

    total_pop = sum(n.population for n in nodes)
    food_needed = total_pop * FOOD_PER_CAPITA * params.food_capacity_margin
    n_farms = max(1, math.ceil(food_needed / RECIPES["farm"]["base_output"]))
    kind_counts = {kind: params.n_enterprises_per_kind for kind in ENTERPRISE_KINDS}
    kind_counts["farm"] = n_farms

    kinds = []
    for kind in ENTERPRISE_KINDS:
        kinds.extend([kind] * kind_counts[kind])
    rng.shuffle(kinds)

    enterprises = []
    next_id = 0

    def _add(kind: str, node_id: int) -> None:
        nonlocal next_id
        ent = Enterprise(
            id=next_id, node_id=node_id, kind=kind, capacity=RECIPES[kind]["base_output"]
        )
        enterprises.append(ent)
        nodes_by_id[node_id].enterprise_ids.append(ent.id)
        next_id += 1

    for kind in kinds:
        _add(kind, rng.choice(_eligible(node_ids, kind)))

    for state in states:
        present = {e.kind for e in enterprises if e.node_id in state.node_ids}
        for kind in ENTERPRISE_KINDS:
            if kind not in present:
                _add(kind, rng.choice(_eligible(state.node_ids, kind)))

    return enterprises
