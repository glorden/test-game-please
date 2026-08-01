import heapq

from sim.goods import FUEL, SURPLUS_THRESHOLD_FRACTION, TRANSPORT_FUEL_PER_UNIT_TICK
from sim.policy import PlayerPolicy
from sim.world import Cargo, World

EPS = 1e-9


def dispatch_logistics(
    world: World,
    shortages: set[tuple[int, str]],
    surpluses: set[tuple[int, str]],
    unmet: dict[tuple[int, str], float],
    policy: PlayerPolicy | None = None,
) -> list[dict]:
    dispatches: list[dict] = []
    if not shortages or not surpluses:
        return dispatches

    remaining_capacity = {edge_id: edge.current_capacity for edge_id, edge in world.edges.items()}
    adjacency = _build_adjacency(world)

    surplus_by_good: dict[str, list[int]] = {}
    for node_id, good in surpluses:
        if policy is not None and node_id == policy.node_id and good in policy.hoard:
            continue  # player is withholding this good from automatic export
        surplus_by_good.setdefault(good, []).append(node_id)

    def _rushed(key: tuple[int, str]) -> bool:
        return policy is not None and key[0] == policy.node_id and key[1] in policy.rush

    # key[1] (good) as a final tiebreaker matters: two different goods at the same
    # node can land on the exact same unmet magnitude, and without a full tiebreak
    # the leftover ordering would fall back to `shortages` set-iteration order,
    # which is not stable across processes (str hashing is randomized per run).
    # `not _rushed(key)` is a constant (True) for every item when policy is None,
    # so the sort degenerates exactly to the old 3-tuple key in that case.
    ordered_shortages = sorted(
        shortages, key=lambda key: (not _rushed(key), -unmet.get(key, 0.0), key[0], key[1])
    )

    for node_id, good in ordered_shortages:
        magnitude = unmet.get((node_id, good), 0.0)
        if magnitude <= EPS:
            continue

        donor_candidates = surplus_by_good.get(good, [])
        if not donor_candidates:
            continue

        dist, path_edges = _shortest_paths(world, adjacency, node_id, remaining_capacity)

        reachable = [d for d in donor_candidates if d != node_id and d in dist]
        if not reachable:
            continue
        reachable.sort(key=lambda d: (dist[d], d))
        donor_id = reachable[0]
        donor = world.nodes[donor_id]

        path = path_edges[donor_id]
        if not path:
            continue
        transit_time = dist[donor_id]
        bottleneck = min(remaining_capacity[edge_id] for edge_id in path)

        exportable = donor.storage[good] - SURPLUS_THRESHOLD_FRACTION * donor.storage_cap
        rate = TRANSPORT_FUEL_PER_UNIT_TICK
        if good == FUEL:
            max_qty_by_fuel = donor.storage[FUEL] / (1 + transit_time * rate)
        else:
            max_qty_by_fuel = donor.storage[FUEL] / (transit_time * rate)

        qty = min(magnitude, exportable, bottleneck, max_qty_by_fuel)
        if qty <= EPS:
            continue

        transport_cost = qty * transit_time * rate
        if good == FUEL:
            donor.storage[FUEL] -= qty + transport_cost
        else:
            donor.storage[FUEL] -= transport_cost
            donor.storage[good] -= qty

        for edge_id in path:
            remaining_capacity[edge_id] -= qty

        cargo_id = world.next_cargo_id
        world.next_cargo_id += 1
        world.cargo[cargo_id] = Cargo(
            id=cargo_id,
            good=good,
            qty=qty,
            origin=donor_id,
            destination=node_id,
            edge_path=path,
            ticks_remaining=transit_time,
        )
        dispatches.append(
            {
                "good": good,
                "qty": qty,
                "origin": donor_id,
                "destination": node_id,
                "edge_path": list(path),
                "transit_time": transit_time,
                # used by H3's cascade heuristic: how much of the donor's
                # pre-dispatch exportable buffer did this one shipment use up?
                # (qty is capped at `exportable`, so the donor's post-dispatch
                # storage can never actually cross the surplus threshold from a
                # single shipment - "used most of the buffer" is the real signal.)
                "donor_exportable_before": exportable,
                "transport_cost": transport_cost,
            }
        )

    return dispatches


def _build_adjacency(world: World) -> dict[int, list[tuple[int, int]]]:
    adjacency: dict[int, list[tuple[int, int]]] = {node_id: [] for node_id in world.nodes}
    for edge in world.edges.values():
        adjacency[edge.a].append((edge.b, edge.id))
        adjacency[edge.b].append((edge.a, edge.id))
    return adjacency


def _shortest_paths(
    world: World,
    adjacency: dict[int, list[tuple[int, int]]],
    start: int,
    remaining_capacity: dict[int, float],
) -> tuple[dict[int, int], dict[int, list[int]]]:
    """Dijkstra by transit_time, skipping edges with no remaining capacity this tick.
    Tie-breaking is deterministic: heapq compares (distance, node_id) tuples, so
    equal-distance nodes pop in ascending node_id order."""
    dist: dict[int, int] = {start: 0}
    path_edges: dict[int, list[int]] = {start: []}
    visited: set[int] = set()
    heap: list[tuple[int, int]] = [(0, start)]

    while heap:
        d, node_id = heapq.heappop(heap)
        if node_id in visited:
            continue
        visited.add(node_id)
        for neighbor, edge_id in adjacency[node_id]:
            if remaining_capacity[edge_id] <= EPS:
                continue
            nd = d + world.edges[edge_id].transit_time
            if neighbor not in dist or nd < dist[neighbor]:
                dist[neighbor] = nd
                path_edges[neighbor] = path_edges[node_id] + [edge_id]
                heapq.heappush(heap, (nd, neighbor))

    return dist, path_edges
