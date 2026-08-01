import dataclasses
import hashlib
import json
import time
from pathlib import Path

from sim.world import World

EPS = 1e-9

H1_MIN_EPISODE_LENGTH = 5
H2_FREEZE_WINDOW = 50
H2_FREEZE_NEAR_FULL_FRACTION = 0.95
H3_CASCADE_WINDOW = 30
H3_MIN_CASCADE_EVENTS = 3
H3_DRAWDOWN_FRACTION = 0.5  # dispatch must use >= this share of donor's exportable buffer


def build_report(world: World, history: list[dict], params) -> dict:
    episodes = _compute_episodes(history)
    h1 = _check_h1(episodes)
    h2 = _check_h2(world, history)
    cascade_events = _compute_cascade_events(history)
    h3 = {
        "passed": len(cascade_events) >= H3_MIN_CASCADE_EVENTS,
        "cascade_events": len(cascade_events),
    }

    now = time.localtime()
    return {
        "seed": params.seed,
        "ticks": params.ticks,
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S", now),
        "generated_at_compact": time.strftime("%Y%m%d-%H%M%S", now),
        "h1": h1,
        "h2": h2,
        "h3": h3,
        "cascade_events_detail": cascade_events,
        "episode_histogram": _episode_histogram(episodes),
        "edge_utilization": _compute_edge_utilization(history, world.edges),
        "edge_load_stats": _compute_edge_load_stats(history, world.edges),
        "fuel_transport_share": _compute_fuel_transport_share(history),
        "transport_radius": _compute_transport_radius(history),
        "front_shift_events": _compute_front_shift_events(history),
        "episodes": episodes,
    }


def _compute_episodes(history: list[dict]) -> dict[tuple[int, str], list[int]]:
    """(node_id, good) -> list of consecutive-tick shortage-episode lengths."""
    episodes: dict[tuple[int, str], list[int]] = {}
    open_since: dict[tuple[int, str], int] = {}

    last_tick = 0
    for snap in history:
        tick = snap["tick"]
        last_tick = tick
        active = snap["shortages"]
        for key in list(open_since):
            if key not in active:
                start = open_since.pop(key)
                episodes.setdefault(key, []).append(tick - start)
        for key in active:
            if key not in open_since:
                open_since[key] = tick

    end_tick = last_tick + 1
    for key, start in open_since.items():
        episodes.setdefault(key, []).append(end_tick - start)

    return episodes


def _episode_histogram(episodes: dict[tuple[int, str], list[int]]) -> dict[int, int]:
    histogram: dict[int, int] = {}
    for lengths in episodes.values():
        for length in lengths:
            histogram[length] = histogram.get(length, 0) + 1
    return dict(sorted(histogram.items()))


def _check_h1(episodes: dict[tuple[int, str], list[int]]) -> dict:
    lengths = [length for lst in episodes.values() for length in lst]
    max_length = max(lengths) if lengths else 0
    qualifying = sum(1 for length in lengths if length > H1_MIN_EPISODE_LENGTH)
    return {
        "passed": max_length > H1_MIN_EPISODE_LENGTH,
        "max_episode_length": max_length,
        "qualifying_episodes": qualifying,
    }


def _check_h2(world: World, history: list[dict]) -> dict:
    total_cells = len(world.nodes) * 4  # 4 goods per node
    final_storage_sum = sum(history[-1]["storage_totals"].values()) if history else 0.0
    collapsed = final_storage_sum <= EPS

    frozen = False
    freeze_start_tick = None
    consecutive = 0
    for snap in history:
        near_full_ratio = snap["near_full_count"] / total_cells if total_cells else 0.0
        no_dispatch = len(snap["dispatches"]) == 0
        if near_full_ratio >= H2_FREEZE_NEAR_FULL_FRACTION and no_dispatch:
            if consecutive == 0:
                freeze_start_tick = snap["tick"]
            consecutive += 1
            if consecutive >= H2_FREEZE_WINDOW:
                frozen = True
                break
        else:
            consecutive = 0
            freeze_start_tick = None

    return {
        "passed": not collapsed and not frozen,
        "collapsed": collapsed,
        "frozen": frozen,
        "final_storage_sum": final_storage_sum,
        "freeze_start_tick": freeze_start_tick if frozen else None,
    }


def _compute_cascade_events(history: list[dict], window: int = H3_CASCADE_WINDOW) -> list[dict]:
    shortage_ticks: dict[tuple[int, str], list[int]] = {}
    for snap in history:
        for key in snap["shortages"]:
            shortage_ticks.setdefault(key, []).append(snap["tick"])

    events = []
    for snap in history:
        tick = snap["tick"]
        for dispatch in snap["dispatches"]:
            before = dispatch["donor_exportable_before"]
            if before <= EPS or dispatch["qty"] < H3_DRAWDOWN_FRACTION * before:
                continue  # this shipment didn't meaningfully deplete the donor
            donor_key = (dispatch["origin"], dispatch["good"])
            later = [t for t in shortage_ticks.get(donor_key, []) if tick < t <= tick + window]
            if later:
                events.append(
                    {
                        "trigger_tick": tick,
                        "donor": dispatch["origin"],
                        "recipient": dispatch["destination"],
                        "good": dispatch["good"],
                        "donor_shortage_tick": min(later),
                    }
                )
    return events


def _compute_edge_utilization(history: list[dict], edges: dict[int, object]) -> dict[int, float]:
    # Denominator is base_capacity, not current_capacity: M4 varies
    # current_capacity tick to tick (front proximity/breaks), and only the
    # final tick's value is available here (world.edges reflects run end) -
    # dividing by that would silently compare shipments from earlier, higher-
    # capacity ticks against a possibly-broken final value, producing bogus
    # >100% utilization. base_capacity is the stable, always-valid reference.
    shipped = {edge_id: 0.0 for edge_id in edges}
    for snap in history:
        for dispatch in snap["dispatches"]:
            for edge_id in dispatch["edge_path"]:
                shipped[edge_id] += dispatch["qty"]

    n_ticks = len(history)
    utilization = {}
    for edge_id, edge in edges.items():
        denom = edge.base_capacity * n_ticks
        utilization[edge_id] = shipped[edge_id] / denom if denom > EPS else 0.0
    return utilization


def _compute_edge_load_stats(history: list[dict], edges: dict[int, object]) -> dict:
    """M0 diagnostic: per-tick (not run-averaged) edge utilization - answers
    whether the capacity limit actually constrains logistics or is decorative."""
    per_edge_load: dict[int, list[float]] = {edge_id: [] for edge_id in edges}
    for snap in history:
        tick_load = {edge_id: 0.0 for edge_id in edges}
        for dispatch in snap["dispatches"]:
            for edge_id in dispatch["edge_path"]:
                tick_load[edge_id] += dispatch["qty"]
        for edge_id, load in tick_load.items():
            per_edge_load[edge_id].append(load)

    per_edge_stats = {}
    max_utilization_overall = 0.0
    near_full_cells = 0
    total_cells = 0
    sum_of_avgs = 0.0

    for edge_id, edge in edges.items():
        loads = per_edge_load[edge_id]
        cap = edge.base_capacity
        fractions = [load / cap for load in loads] if cap > EPS else [0.0] * len(loads)
        avg = sum(fractions) / len(fractions) if fractions else 0.0
        mx = max(fractions) if fractions else 0.0
        per_edge_stats[edge_id] = {"avg_utilization": avg, "max_utilization": mx}
        sum_of_avgs += avg
        max_utilization_overall = max(max_utilization_overall, mx)
        for f in fractions:
            total_cells += 1
            if f >= 0.95:
                near_full_cells += 1

    return {
        "per_edge": per_edge_stats,
        "mean_avg_utilization": sum_of_avgs / len(edges) if edges else 0.0,
        "max_utilization_overall": max_utilization_overall,
        "near_full_tick_fraction": near_full_cells / total_cells if total_cells else 0.0,
    }


def _compute_fuel_transport_share(history: list[dict]) -> dict:
    """M0 diagnostic: what share of total fuel expenditure goes to transport vs
    production/upkeep - answers whether transport cost influences anything or
    is noise (money/pricing questions are out of scope, this is purely physical)."""
    transport = sum(snap.get("fuel_spent_transport", 0.0) for snap in history)
    production = sum(snap.get("fuel_spent_production", 0.0) for snap in history)
    total = transport + production
    return {
        "fuel_spent_transport": transport,
        "fuel_spent_production": production,
        "transport_share": transport / total if total > EPS else 0.0,
    }


def _compute_transport_radius(history: list[dict]) -> dict:
    """M3 diagnostic: qty-weighted average transit_time actually shipped -
    answers whether raising transport cost visibly shortens shipments
    (logistics basins forming around hubs) or long-haul trade persists."""
    total_qty = 0.0
    qty_weighted_ticks = 0.0
    unweighted_ticks = 0
    n_dispatches = 0
    for snap in history:
        for dispatch in snap["dispatches"]:
            qty = dispatch["qty"]
            tt = dispatch["transit_time"]
            total_qty += qty
            qty_weighted_ticks += qty * tt
            unweighted_ticks += tt
            n_dispatches += 1
    return {
        "avg_transit_ticks_by_qty": qty_weighted_ticks / total_qty if total_qty > EPS else 0.0,
        "avg_transit_ticks_unweighted": unweighted_ticks / n_dispatches if n_dispatches else 0.0,
        "dispatch_count": n_dispatches,
        "total_qty_shipped": total_qty,
    }


def _compute_front_shift_events(history: list[dict]) -> list[dict]:
    """M6 diagnostic: every tick a node changed hands - empty whenever
    World.front_movement_enabled is False (the default), since front_shift
    is always None in that case."""
    return [snap["front_shift"] for snap in history if snap.get("front_shift")]


def print_verdict(report: dict) -> None:
    h1, h2, h3 = report["h1"], report["h2"], report["h3"]
    line = "=" * 60
    print()
    print(line)
    print(f"VERDICT  seed={report['seed']}  ticks={report['ticks']}")
    print(line)
    print(
        f"H1 (shortages emerge):   {'PASS' if h1['passed'] else 'FAIL'}  "
        f"max_episode={h1['max_episode_length']}  qualifying_episodes={h1['qualifying_episodes']}"
    )
    print(
        f"H2 (no collapse/freeze): {'PASS' if h2['passed'] else 'FAIL'}  "
        f"collapsed={h2['collapsed']}  frozen={h2['frozen']}"
        + (f"  freeze_start={h2['freeze_start_tick']}" if h2["frozen"] else "")
    )
    print(
        f"H3 (cascades):           {'PASS' if h3['passed'] else 'FAIL'}  "
        f"cascade_events={h3['cascade_events']}"
    )
    print(line)
    els = report["edge_load_stats"]
    fts = report["fuel_transport_share"]
    print(
        f"M0 edge load:  mean_avg={els['mean_avg_utilization'] * 100:5.1f}%  "
        f"max={els['max_utilization_overall'] * 100:5.1f}%  "
        f"near_full_cells={els['near_full_tick_fraction'] * 100:5.1f}%"
    )
    print(
        f"M0 fuel share: transport={fts['transport_share'] * 100:5.1f}%  "
        f"(transport={fts['fuel_spent_transport']:.1f}, production={fts['fuel_spent_production']:.1f})"
    )
    tr = report["transport_radius"]
    print(
        f"M3 transport radius: avg_ticks_by_qty={tr['avg_transit_ticks_by_qty']:.2f}  "
        f"dispatches={tr['dispatch_count']}"
    )
    fse = report["front_shift_events"]
    if fse:
        by_state: dict[int, int] = {}
        for ev in fse:
            by_state[ev["to_state"]] = by_state.get(ev["to_state"], 0) + 1
        print(f"M6 front shifts: {len(fse)} total  gains_by_state={by_state}")
    print(line)


def dump_json(world: World, history: list[dict], params, report: dict, path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    payload = {
        "params": dataclasses.asdict(params),
        "world": dataclasses.asdict(world),
        "history": [_snapshot_to_jsonable(snap) for snap in history],
        "report": _report_to_jsonable(report),
    }
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def fingerprint(history: list[dict], report: dict) -> str:
    """Deterministic hash of a run's full history + verdict, for cross-process
    self-test comparison. Cross-process (not just cross-call) matters because
    Python's string hashing is randomized per-process by default, which can
    leak into set-iteration-order-dependent bugs that an in-process rerun
    would never surface (see logistics.py's ordered_shortages tiebreak)."""
    report_for_hash = {
        k: v for k, v in report.items() if k not in ("generated_at", "generated_at_compact")
    }
    payload = {
        "history": [_snapshot_to_jsonable(snap) for snap in history],
        "report": _report_to_jsonable(report_for_hash),
    }
    blob = json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


def _snapshot_to_jsonable(snap: dict) -> dict:
    # shortages/surpluses are sets, unmet is a dict keyed by (node_id, good) tuples -
    # none of those have a canonical iteration order in Python (str hashing is
    # randomized per-process), so every conversion here sorts explicitly. Without
    # this, two fully-deterministic runs could still serialize to different JSON
    # byte content, and a fingerprint hash over that content would falsely differ.
    out = dict(snap)
    out["shortages"] = [[node_id, good] for node_id, good in sorted(snap["shortages"])]
    out["surpluses"] = [[node_id, good] for node_id, good in sorted(snap["surpluses"])]
    out["unmet"] = [
        [node_id, good, amount] for (node_id, good), amount in sorted(snap["unmet"].items())
    ]
    return out


def _report_to_jsonable(report: dict) -> dict:
    out = dict(report)
    out["episodes"] = [
        {"node": node_id, "good": good, "lengths": lengths}
        for (node_id, good), lengths in sorted(report["episodes"].items())
    ]
    return out
