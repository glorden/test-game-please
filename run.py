import argparse
import sys
from pathlib import Path

from sim import render_html, report
from sim.generate import SimParams, generate_world
from sim.tick import advance_tick


def run_once(params: SimParams, quiet: bool = False):
    world = generate_world(params)
    total_capacity = sum(edge.capacity for edge in world.edges.values())
    history = []

    for _ in range(params.ticks):
        snap = advance_tick(world)
        history.append(snap)
        if not quiet:
            edge_units = sum(d["qty"] * len(d["edge_path"]) for d in snap["dispatches"])
            avg_util = (edge_units / total_capacity) if total_capacity > 0 else 0.0
            print(
                f"tick {snap['tick']:4d}  deficits={len(snap['shortages']):3d}  "
                f"cargo_in_transit={snap['cargo_in_transit']:3d}  "
                f"avg_edge_util={avg_util * 100:5.1f}%"
            )

    return world, history


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="world-sim: deterministic economic simulation")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--ticks", type=int, default=200)
    parser.add_argument("--out-dir", default="runs")
    parser.add_argument("--quiet", action="store_true", help="suppress per-tick console lines")
    parser.add_argument(
        "--self-test",
        action="store_true",
        help="run the same seed twice in-process and compare results (determinism check)",
    )
    args = parser.parse_args(argv)

    params = SimParams(seed=args.seed, ticks=args.ticks)

    if args.self_test:
        _, history_a = run_once(params, quiet=True)
        _, history_b = run_once(params, quiet=True)
        match = history_a == history_b
        print(f"SELF-TEST (seed={args.seed}, ticks={args.ticks}): {'OK' if match else 'MISMATCH'}")
        return 0 if match else 1

    world, history = run_once(params, quiet=args.quiet)

    run_report = report.build_report(world, history, params)
    report.print_verdict(run_report)

    stem = f"{args.seed}_{run_report['generated_at_compact']}"
    out_dir = Path(args.out_dir)
    json_path = out_dir / f"{stem}.json"
    html_path = out_dir / f"{stem}.html"

    report.dump_json(world, history, params, run_report, json_path)
    render_html.render(world, history, run_report, html_path)

    print(f"\nJSON: {json_path}")
    print(f"HTML: {html_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
