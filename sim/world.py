from dataclasses import dataclass


@dataclass
class Enterprise:
    id: int
    node_id: int
    kind: str  # "mine" | "refinery" | "metallurgy" | "farm"
    capacity: float  # max output of its primary good per tick


@dataclass
class Node:
    id: int
    name: str
    state_id: int | None  # None = neutral
    population: int
    storage: dict[str, float]  # good -> qty
    storage_cap: float
    enterprise_ids: list[int]
    distance_to_front: int = -1  # hops to nearest front edge; -1 = unset/unreachable


@dataclass
class Edge:
    id: int
    a: int
    b: int
    base_capacity: float  # units/tick, as designed at generation time
    current_capacity: float  # units/tick, actually available this tick
    transit_time: int  # ticks
    cross_border: bool
    broken_ticks_remaining: int = 0  # M4: >0 while a front-proximity break is in effect


@dataclass
class Cargo:
    id: int
    good: str
    qty: float
    origin: int
    destination: int
    edge_path: list[int]
    ticks_remaining: int


@dataclass
class State:
    id: int
    name: str
    capital_node: int
    node_ids: list[int]


@dataclass
class World:
    tick: int
    seed: int
    nodes: dict[int, Node]
    edges: dict[int, Edge]
    enterprises: dict[int, Enterprise]
    states: dict[int, State]
    cargo: dict[int, Cargo]
    next_cargo_id: int
    front_edges: list[int]  # M4: edge ids directly separating the two states
    nodes_per_state: int = 0  # M6: original allocation per state, for overextension damping
    front_movement_enabled: bool = False  # M6: flag - off means bit-identical to M4/M5 behavior
    front_pressure: float = 0.0  # M6: signed inertia accumulator, see sim/front.py
