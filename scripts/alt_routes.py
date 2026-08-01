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
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sim.generate import SimParams, generate_world  # noqa: E402
from sim.routes import build_adjacency, has_alternate_route  # noqa: E402


def analyze(seed: int) -> dict:
    world = generate_world(SimParams(seed=seed))
    adjacency = build_adjacency(world.edges)
    node_ids = sorted(world.nodes.keys())

    total_pairs = 0
    alt_pairs = 0
    for i, a in enumerate(node_ids):
        for b in node_ids[i + 1 :]:
            total_pairs += 1
            if has_alternate_route(world.edges, adjacency, a, b):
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
        f"have an alternate route within +30% of shortest"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
