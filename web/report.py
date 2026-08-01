from sim.goods import FOOD, FUEL, METAL, RAW
from sim.report import _compute_episodes

GOODS = (RAW, FUEL, METAL, FOOD)
GOOD_LABELS = {RAW: "Сырьё", FUEL: "Топливо", METAL: "Металл", FOOD: "Еда"}
GOOD_COLORS = {RAW: "#9a9a9a", FUEL: "#e0a030", METAL: "#5a9fd4", FOOD: "#6abf69"}


def build_report(session) -> dict:
    with session.lock:
        node_id = session.node_id
        seed = session.params.seed
        score = session.score
        streak = session.streak
        best_streak = session.best_streak
        history = list(session.history)
        storage_history = list(session.node_storage_history)
        health_history = list(session.health_history)
        hoard_counts = dict(session.hoard_toggle_counts)
        rush_counts = dict(session.rush_toggle_counts)
        priority_changes = session.priority_change_count

    episodes_all = _compute_episodes(history)
    node_episodes = {good: lengths for (nid, good), lengths in episodes_all.items() if nid == node_id}
    episode_stats = {
        good: {
            "count": len(node_episodes.get(good, [])),
            "max": max(node_episodes.get(good, []), default=0),
            "total_ticks": sum(node_episodes.get(good, [])),
        }
        for good in GOODS
    }

    return {
        "seed": seed,
        "node_id": node_id,
        "ticks_played": len(history),
        "score": score,
        "streak": streak,
        "best_streak": best_streak,
        "good_labels": GOOD_LABELS,
        "storage_chart": _storage_chart_svg(storage_history),
        "health_chart": _health_chart_svg(health_history),
        "deficit_heatmap": _deficit_heatmap_svg(history, node_id),
        "episode_stats": episode_stats,
        "hoard_counts": {good: hoard_counts.get(good, 0) for good in GOODS},
        "rush_counts": {good: rush_counts.get(good, 0) for good in GOODS},
        "priority_changes": priority_changes,
    }


def _storage_chart_svg(storage_history: list[dict], width: int = 760, height: int = 220, pad: int = 36) -> str:
    if not storage_history:
        return '<p class="empty-note">Ещё нет данных — сыграйте хотя бы один такт.</p>'

    n = len(storage_history)
    max_value = max((snap[good] for snap in storage_history for good in GOODS), default=1.0)
    max_value = max(max_value, 1.0)

    def x(i: int) -> float:
        return pad + (i / max(n - 1, 1)) * (width - 2 * pad)

    def y(value: float) -> float:
        return height - pad - (value / max_value) * (height - 2 * pad)

    lines = []
    for good in GOODS:
        points = " ".join(f"{x(i):.1f},{y(snap[good]):.1f}" for i, snap in enumerate(storage_history))
        lines.append(f'<polyline points="{points}" fill="none" stroke="{GOOD_COLORS[good]}" stroke-width="2"/>')

    legend = "".join(
        f'<circle cx="{pad + i * 90}" cy="14" r="5" fill="{GOOD_COLORS[good]}"/>'
        f'<text x="{pad + i * 90 + 10}" y="18" class="legend-label">{GOOD_LABELS[good]}</text>'
        for i, good in enumerate(GOODS)
    )
    axes = (
        f'<line x1="{pad}" y1="{height - pad}" x2="{width - pad}" y2="{height - pad}" stroke="#3a3d44"/>'
        f'<line x1="{pad}" y1="{pad}" x2="{pad}" y2="{height - pad}" stroke="#3a3d44"/>'
    )
    return f'<svg viewBox="0 0 {width} {height}" class="chart">{axes}{"".join(lines)}{legend}</svg>'


def _health_chart_svg(health_history: list[int], width: int = 760, height: int = 140, pad: int = 30) -> str:
    if not health_history:
        return '<p class="empty-note">Ещё нет данных.</p>'

    n = len(health_history)

    def x(i: int) -> float:
        return pad + (i / max(n - 1, 1)) * (width - 2 * pad)

    def y(value: float) -> float:
        return height - pad - (value / 100.0) * (height - 2 * pad)

    points = " ".join(f"{x(i):.1f},{y(v):.1f}" for i, v in enumerate(health_history))
    bands = (
        f'<rect x="{pad}" y="{y(100):.1f}" width="{width - 2 * pad}" height="{y(70) - y(100):.1f}" fill="#173420"/>'
        f'<rect x="{pad}" y="{y(70):.1f}" width="{width - 2 * pad}" height="{y(40) - y(70):.1f}" fill="#3a2e10"/>'
        f'<rect x="{pad}" y="{y(40):.1f}" width="{width - 2 * pad}" height="{y(0) - y(40):.1f}" fill="#3a1e1e"/>'
    )
    line = f'<polyline points="{points}" fill="none" stroke="#e8e8e8" stroke-width="2"/>'
    return f'<svg viewBox="0 0 {width} {height}" class="chart">{bands}{line}</svg>'


def _deficit_heatmap_svg(history: list[dict], node_id: int, width: int = 760, row_h: int = 22) -> str:
    if not history:
        return '<p class="empty-note">Ещё нет данных.</p>'

    label_w = 60
    n_ticks = len(history)
    cell_w = (width - label_w) / n_ticks
    height = len(GOODS) * row_h + 6
    row_index = {good: i for i, good in enumerate(GOODS)}

    rects = []
    for col, snap in enumerate(history):
        cx = label_w + col * cell_w
        for nid, good in snap["shortages"]:
            if nid != node_id:
                continue
            cy = row_index[good] * row_h
            rects.append(
                f'<rect x="{cx:.1f}" y="{cy:.1f}" width="{cell_w + 0.6:.1f}" '
                f'height="{row_h:.1f}" fill="{GOOD_COLORS[good]}"/>'
            )

    labels = "".join(
        f'<text x="0" y="{i * row_h + row_h * 0.65:.1f}" class="rowlabel">{GOOD_LABELS[good]}</text>'
        for i, good in enumerate(GOODS)
    )
    return (
        f'<svg viewBox="0 0 {width} {height}" class="heatmap">'
        f'<rect x="{label_w}" y="0" width="{width - label_w}" height="{height}" class="heatmap-bg"/>'
        f"{labels}{''.join(rects)}</svg>"
    )
