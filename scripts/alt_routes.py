"""M0 diagnostic (one-off, not wired into report.py): how many node pairs
already have a comparable alternate route in the generated topology - a
second path within +30% of the shortest transit_time?

Answers whether route redundancy exists before M2's hub-and-bypass edges
are added, or whether the current topology gives NPCs no real routing choice
at all. This is a static question about topology, so it ignores current
edge load/capacity entirely - it's not about what dispatch_logistics can
route on a given tick, it's about what paths physically exist.
"""

import argparse
import heapq
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sim.generate import SimParams, generate_world  # noqa: E402

ALT_ROUTE_TOLERANCE = 1.3


def _adjacency(world) -> dict[int, list[tuple[int, int]]]:
    adjacency: dict[int, list[tuple[int, int]]] = {node_id: [] for node_id in world.nodes}
    for edge in world.edges.values():
        adjacency[edge.a].append((edge.b, edge.id))
        adjacency[edge.b].append((edge.a, edge.id))
    return adjacency


def _dijkstra(
    world, adjacency: dict[int, list[tuple[int, int]]], start: int, excluded_edge: int | None = None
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
        for neighbor, edge_id in adjacency[node_id]:
            if edge_id == excluded_edge:
                continue
            nd = d + world.edges[edge_id].transit_time
            if neighbor not in dist or nd < dist[neighbor]:
                dist[neighbor] = nd
                path_edges[neighbor] = path_edges[node_id] + [edge_id]
                heapq.heappush(heap, (nd, neighbor))
    return dist, path_edges


def has_alternate_route(world, adjacency: dict[int, list[tuple[int, int]]], a: int, b: int) -> bool:
    dist1, paths1 = _dijkstra(world, adjacency, a)
    shortest = dist1[b]
    path1 = paths1[b]

    best_alt = None
    for edge_id in path1:
        dist2, _ = _dijkstra(world, adjacency, a, excluded_edge=edge_id)
        if b in dist2 and (best_alt is None or dist2[b] < best_alt):
            best_alt = dist2[b]

    if best_alt is None:
        return False
    return best_alt <= ALT_ROUTE_TOLERANCE * shortest


def analyze(seed: int) -> dict:
    world = generate_world(SimParams(seed=seed))
    adjacency = _adjacency(world)
    node_ids = sorted(world.nodes.keys())

    total_pairs = 0
    alt_pairs = 0
    for i, a in enumerate(node_ids):
        for b in node_ids[i + 1 :]:
            total_pairs += 1
            if has_alternate_route(world, adjacency, a, b):
                alt_pairs += 1

    return {"seed": seed, "total_pairs": total_pairs, "alt_pairs": alt_pairs}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seeds", type=int, nargs="+", default=list(range(1, 13)))
    args = parser.parse_args(argv)

    print(f"{'seed':>6}  {'alt_pairs':>10}  {'total_pairs':>12}  {'share':>7}")
    total_alt = 0
    total_all = 0
    for seed in args.seeds:
        result = analyze(seed)
        total_alt += result["alt_pairs"]
        total_all += result["total_pairs"]
        share = result["alt_pairs"] / result["total_pairs"] if result["total_pairs"] else 0.0
        print(
            f"{seed:>6}  {result['alt_pairs']:>10}  {result['total_pairs']:>12}  {share * 100:>6.1f}%"
        )

    overall_share = total_alt / total_all if total_all else 0.0
    print(
        f"\noverall: {total_alt}/{total_all} pairs ({overall_share * 100:.1f}%) "
        f"have an alternate route within +{int((ALT_ROUTE_TOLERANCE - 1) * 100)}% of shortest"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
