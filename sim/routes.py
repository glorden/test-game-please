"""Route-redundancy helpers shared by scripts/alt_routes.py (M0's one-off
topology diagnostic) and the M5 node-picker screen. Pure read-only analysis
of an already-generated World - no randomness, no simulation state.
"""

import heapq

from sim.world import Edge, World

ALT_ROUTE_TOLERANCE = 1.3


def build_adjacency(edges: dict[int, Edge]) -> dict[int, list[tuple[int, int]]]:
    adjacency: dict[int, list[tuple[int, int]]] = {}
    for edge in edges.values():
        adjacency.setdefault(edge.a, []).append((edge.b, edge.id))
        adjacency.setdefault(edge.b, []).append((edge.a, edge.id))
    return adjacency


def dijkstra(
    edges: dict[int, Edge],
    adjacency: dict[int, list[tuple[int, int]]],
    start: int,
    excluded_edge: int | None = None,
) -> tuple[dict[int, int], dict[int, list[int]]]:
    dist: dict[int, int] = {start: 0}
    path_edges: dict[int, list[int]] = {start: []}
    visited: set[int] = set()
    heap: list[tuple[int, int]] = [(0, start)]
    while heap:
        d, node_id = heapq.heappop(heap)
        if node_id in visited:
            continue
        visited.add(node_id)
        for neighbor, edge_id in adjacency.get(node_id, []):
            if edge_id == excluded_edge:
                continue
            nd = d + edges[edge_id].transit_time
            if neighbor not in dist or nd < dist[neighbor]:
                dist[neighbor] = nd
                path_edges[neighbor] = path_edges[node_id] + [edge_id]
                heapq.heappush(heap, (nd, neighbor))
    return dist, path_edges


def has_alternate_route(
    edges: dict[int, Edge],
    adjacency: dict[int, list[tuple[int, int]]],
    a: int,
    b: int,
    tolerance: float = ALT_ROUTE_TOLERANCE,
) -> bool:
    """Does node b have a second path from a within `tolerance` x the
    shortest transit_time, after removing each edge of the shortest path in
    turn? (M0's diagnostic definition, reused as-is.)"""
    dist1, paths1 = dijkstra(edges, adjacency, a)
    if b not in dist1:
        return False
    shortest = dist1[b]
    path1 = paths1[b]

    best_alt = None
    for edge_id in path1:
        dist2, _ = dijkstra(edges, adjacency, a, excluded_edge=edge_id)
        if b in dist2 and (best_alt is None or dist2[b] < best_alt):
            best_alt = dist2[b]

    if best_alt is None:
        return False
    return best_alt <= tolerance * shortest


def has_backup_route(
    edges: dict[int, Edge], adjacency: dict[int, list[tuple[int, int]]], node_id: int
) -> bool:
    """M5: does this node have any way to reach the rest of the network
    other than its single cheapest (lowest transit_time) edge? A node with
    degree 1 - or one whose only fast edge is a bridge - has none; per M2's
    own spec text, that's normal and honest for small nodes, not a bug."""
    incident = adjacency.get(node_id, [])
    if len(incident) <= 1:
        return False
    cheapest_edge_id = min((edge_id for _, edge_id in incident), key=lambda eid: edges[eid].transit_time)
    dist, _ = dijkstra(edges, adjacency, node_id, excluded_edge=cheapest_edge_id)
    return len(dist) > 1


def count_neighbor_producers(world: World, node_id: int, adjacency: dict[int, list[tuple[int, int]]], kind: str) -> int:
    """M5: how many directly-adjacent (1 hop) nodes host at least one
    enterprise of `kind` - a cheap, honest proxy for "how many potential
    nearby suppliers does this node have for the good `kind` makes"."""
    count = 0
    for neighbor_id, _ in adjacency.get(node_id, []):
        neighbor = world.nodes[neighbor_id]
        if any(world.enterprises[eid].kind == kind for eid in neighbor.enterprise_ids):
            count += 1
    return count
