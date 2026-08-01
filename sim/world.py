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


@dataclass
class Edge:
    id: int
    a: int
    b: int
    base_capacity: float  # units/tick, as designed at generation time
    current_capacity: float  # units/tick, actually available this tick (M4 will vary this)
    transit_time: int  # ticks
    cross_border: bool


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
    nodes: dict[int, Node]
    edges: dict[int, Edge]
    enterprises: dict[int, Enterprise]
    states: dict[int, State]
    cargo: dict[int, Cargo]
    next_cargo_id: int
