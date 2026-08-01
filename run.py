import argparse
import subprocess
import sys
from pathlib import Path

from sim import render_html, report
from sim.generate import SimParams, generate_world
from sim.tick import advance_tick


def run_once(params: SimParams, quiet: bool = False):
    world = generate_world(params)
    total_capacity = sum(edge.base_capacity for edge in world.edges.values())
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
        help="run the same seed in two independent processes and compare results "
        "(determinism check - catches hash-seed-dependent bugs an in-process rerun can't)",
    )
    parser.add_argument("--self-test-emit", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument(
        "--front-movement",
        action="store_true",
        help="M6 (flagged experiment): enable front-line movement. Off by default - "
        "behavior is bit-identical to M5 without this flag.",
    )
    args = parser.parse_args(argv)

    params = SimParams(seed=args.seed, ticks=args.ticks, front_movement_enabled=args.front_movement)

    if args.self_test_emit:
        world, history = run_once(params, quiet=True)
        run_report = report.build_report(world, history, params)
        print(report.fingerprint(history, run_report))
        return 0

    if args.self_test:
        cmd = [
            sys.executable, __file__,
            "--seed", str(args.seed), "--ticks", str(args.ticks), "--self-test-emit",
        ]
        if args.front_movement:
            cmd.append("--front-movement")
        proc_a = subprocess.run(cmd, capture_output=True, text=True)
        proc_b = subprocess.run(cmd, capture_output=True, text=True)
        fp_a, fp_b = proc_a.stdout.strip(), proc_b.stdout.strip()
        ok = proc_a.returncode == 0 and proc_b.returncode == 0 and fp_a == fp_b and bool(fp_a)
        print(f"SELF-TEST (seed={args.seed}, ticks={args.ticks}, cross-process): {'OK' if ok else 'MISMATCH'}")
        if not ok:
            print(f"  process A: rc={proc_a.returncode} fingerprint={fp_a!r}")
            print(f"  process B: rc={proc_b.returncode} fingerprint={fp_b!r}")
            if proc_a.stderr:
                print(f"  process A stderr: {proc_a.stderr[-500:]}")
        return 0 if ok else 1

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
