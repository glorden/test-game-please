import random
from dataclasses import dataclass

from sim.goods import FOOD, FUEL, METAL, RAW, RECIPES
from sim.world import Edge, Enterprise, Node, State, World

ENTERPRISE_KINDS = ["mine", "refinery", "metallurgy", "farm"]


@dataclass
class SimParams:
    seed: int = 1
    ticks: int = 200
    n_nodes: int = 20
    n_edges: int = 30
    nodes_per_state: int = 9
    n_neutral: int = 2
    n_enterprises_per_kind: int = 11
    storage_cap: float = 1000.0
    initial_stock_fraction: float = 0.2
    population_range: tuple[int, int] = (500, 5000)
    edge_capacity_range: tuple[float, float] = (20.0, 60.0)
    edge_transit_time_range: tuple[int, int] = (1, 4)
    state_names: tuple[str, str] = ("State A", "State B")


def generate_world(params: SimParams) -> World:
    rng = random.Random(params.seed)

    nodes = _generate_nodes(params, rng)
    edges = _generate_edges(params, rng)
    states = _assign_states(params, rng, nodes)

    nodes_by_id = {n.id: n for n in nodes}
    _set_cross_border(edges, nodes_by_id)

    enterprises = _place_enterprises(params, rng, nodes, states)

    return World(
        tick=0,
        nodes=nodes_by_id,
        edges={e.id: e for e in edges},
        enterprises={e.id: e for e in enterprises},
        states={s.id: s for s in states},
        cargo={},
        next_cargo_id=0,
    )


def _generate_nodes(params: SimParams, rng: random.Random) -> list[Node]:
    nodes = []
    for i in range(params.n_nodes):
        population = rng.randint(*params.population_range)
        storage = {
            good: params.storage_cap * params.initial_stock_fraction
            for good in (RAW, FUEL, METAL, FOOD)
        }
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
    return nodes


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


def _generate_edge_topology(params: SimParams, rng: random.Random) -> list[tuple[int, int]]:
    node_ids = list(range(params.n_nodes))
    tree_pairs = _spanning_tree_pairs(node_ids, rng)
    seen = {frozenset(pair) for pair in tree_pairs}
    edge_pairs = list(tree_pairs)

    all_possible = [(a, b) for a in node_ids for b in node_ids if a < b]
    rng.shuffle(all_possible)
    for a, b in all_possible:
        if len(edge_pairs) >= params.n_edges:
            break
        key = frozenset((a, b))
        if key in seen:
            continue
        seen.add(key)
        edge_pairs.append((a, b))

    if len(edge_pairs) < params.n_edges:
        raise ValueError(
            f"only {len(edge_pairs)} distinct node pairs available, need {params.n_edges}"
        )
    return edge_pairs


def _generate_edges(params: SimParams, rng: random.Random) -> list[Edge]:
    edge_pairs = _generate_edge_topology(params, rng)
    edges = []
    for i, (a, b) in enumerate(edge_pairs):
        edges.append(
            Edge(
                id=i,
                a=a,
                b=b,
                capacity=rng.uniform(*params.edge_capacity_range),
                transit_time=rng.randint(*params.edge_transit_time_range),
                cross_border=False,  # filled in once states are assigned
            )
        )
    return edges


def _assign_states(params: SimParams, rng: random.Random, nodes: list[Node]) -> list[State]:
    shuffled_ids = [n.id for n in nodes]
    rng.shuffle(shuffled_ids)

    states = []
    idx = 0
    for state_id, name in enumerate(params.state_names):
        chunk = shuffled_ids[idx : idx + params.nodes_per_state]
        idx += params.nodes_per_state
        states.append(State(id=state_id, name=name, capital_node=chunk[0], node_ids=chunk))

    nodes_by_id = {n.id: n for n in nodes}
    for state in states:
        for node_id in state.node_ids:
            nodes_by_id[node_id].state_id = state.id
    # remaining shuffled_ids[idx:] stay state_id=None (neutral)
    return states


def _set_cross_border(edges: list[Edge], nodes_by_id: dict[int, Node]) -> None:
    for edge in edges:
        edge.cross_border = nodes_by_id[edge.a].state_id != nodes_by_id[edge.b].state_id


def _place_enterprises(
    params: SimParams, rng: random.Random, nodes: list[Node], states: list[State]
) -> list[Enterprise]:
    nodes_by_id = {n.id: n for n in nodes}
    node_ids = [n.id for n in nodes]

    kinds = []
    for kind in ENTERPRISE_KINDS:
        kinds.extend([kind] * params.n_enterprises_per_kind)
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
        _add(kind, rng.choice(node_ids))

    for state in states:
        present = {e.kind for e in enterprises if e.node_id in state.node_ids}
        for kind in ENTERPRISE_KINDS:
            if kind not in present:
                _add(kind, rng.choice(state.node_ids))

    return enterprises
