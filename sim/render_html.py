from pathlib import Path

from sim.world import World

GOODS = ("raw", "fuel", "metal", "food")
GOOD_COLORS = {"raw": "#9a9a9a", "fuel": "#e0a030", "metal": "#5a9fd4", "food": "#6abf69"}

_CSS = """
:root { color-scheme: dark; }
* { box-sizing: border-box; }
body { background:#14161a; color:#e8e6e1; font-family: system-ui, -apple-system, sans-serif;
       margin:0; padding:24px 16px; }
.report { max-width: 900px; margin: 0 auto; }
h1 { font-size:1.4rem; margin:0 0 4px; }
h2 { font-size:1.05rem; margin: 30px 0 10px; border-bottom:1px solid #2c2f36; padding-bottom:6px; }
h3 { font-size:0.85rem; margin: 18px 0 4px; opacity:0.75; font-weight:600; }
.meta { opacity:0.6; font-size:0.85rem; margin-bottom:16px; }
.badges { display:flex; gap:12px; margin: 14px 0 22px; flex-wrap: wrap; }
.badge { padding:10px 16px; border-radius:8px; font-size:0.9rem; min-width: 200px; }
.badge.pass { background:#173420; border:1px solid #2f6b40; }
.badge.fail { background:#3a1e1e; border:1px solid #7a3a3a; }
.badge .label { font-weight:600; display:block; margin-bottom:2px; }
.badge .detail { opacity:0.75; font-size:0.78rem; }
svg.chart, svg.heatmap { width:100%; height:auto; display:block; }
.legend-label { font-size:11px; fill:#e8e6e1; }
.axislabel, .rowlabel { font-size:9px; fill:#9a9890; }
.bar { fill:#5a9fd4; }
.heatmap-bg { fill:#1c1e23; }
.empty-note { opacity:0.6; font-size:0.85rem; font-style:italic; }
section { margin-bottom: 6px; }
footer { margin-top: 32px; opacity:0.5; font-size:0.75rem; }
"""


def render(world: World, history: list[dict], report: dict, path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    node_ids = sorted(world.nodes.keys())

    header = _render_header(report)
    storage_chart = _line_chart(history)
    heatmaps = "".join(
        f'<h3>{good}</h3>{_heatmap(history, good, node_ids)}' for good in GOODS
    )
    histogram_svg = _histogram_chart(report["episode_histogram"])
    edges_svg = _edge_bars(report["edge_utilization"], world.edges)

    doc = f"""<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>world-sim seed={report['seed']}</title>
<style>{_CSS}</style>
</head>
<body>
<div class="report">
{header}
<section><h2>Складские остатки во времени</h2>{storage_chart}</section>
<section><h2>Тепловая карта дефицита (узел &times; такт)</h2>{heatmaps}</section>
<section><h2>Длины эпизодов дефицита</h2>{histogram_svg}</section>
<section><h2>Загруженность рёбер (топ-15)</h2>{edges_svg}</section>
<footer>world-sim &middot; runs/{report['seed']}_{report['generated_at_compact']}.html</footer>
</div>
</body>
</html>"""

    path.write_text(doc, encoding="utf-8")


def _render_header(report: dict) -> str:
    h1, h2, h3 = report["h1"], report["h2"], report["h3"]

    def badge(name: str, passed: bool, detail: str) -> str:
        cls = "pass" if passed else "fail"
        status = "PASS" if passed else "FAIL"
        return (
            f'<div class="badge {cls}"><span class="label">{name}: {status}</span>'
            f'<span class="detail">{detail}</span></div>'
        )

    badges = (
        badge(
            "H1 дефициты",
            h1["passed"],
            f"макс. эпизод {h1['max_episode_length']} тактов, эпизодов &gt;5: {h1['qualifying_episodes']}",
        )
        + badge(
            "H2 без коллапса/заморозки",
            h2["passed"],
            f"коллапс={h2['collapsed']}, заморозка={h2['frozen']}",
        )
        + badge("H3 каскады", h3["passed"], f"каскадных событий: {h3['cascade_events']}")
    )

    return (
        f"<h1>world-sim &mdash; прогон seed={report['seed']}</h1>"
        f"<div class=\"meta\">тактов: {report['ticks']} &middot; сгенерировано: {report['generated_at']}</div>"
        f'<div class="badges">{badges}</div>'
    )


def _line_chart(history: list[dict], width: int = 860, height: int = 260, pad: int = 40) -> str:
    if not history:
        return '<p class="empty-note">Нет данных.</p>'

    max_tick = history[-1]["tick"] or 1
    max_value = max(
        (snap["storage_totals"][good] for snap in history for good in GOODS), default=1.0
    )
    max_value = max(max_value, 1.0)

    def x(tick: int) -> float:
        return pad + (tick / max_tick) * (width - 2 * pad)

    def y(value: float) -> float:
        return height - pad - (value / max_value) * (height - 2 * pad)

    lines = []
    for good in GOODS:
        points = " ".join(
            f"{x(snap['tick']):.1f},{y(snap['storage_totals'][good]):.1f}" for snap in history
        )
        lines.append(
            f'<polyline points="{points}" fill="none" stroke="{GOOD_COLORS[good]}" stroke-width="2"/>'
        )

    legend = "".join(
        f'<circle cx="{pad + i * 100}" cy="16" r="5" fill="{GOOD_COLORS[good]}"/>'
        f'<text x="{pad + i * 100 + 11}" y="20" class="legend-label">{good}</text>'
        for i, good in enumerate(GOODS)
    )

    axes = (
        f'<line x1="{pad}" y1="{height - pad}" x2="{width - pad}" y2="{height - pad}" '
        f'stroke="#3a3d44"/>'
        f'<line x1="{pad}" y1="{pad}" x2="{pad}" y2="{height - pad}" stroke="#3a3d44"/>'
    )

    return (
        f'<svg viewBox="0 0 {width} {height}" class="chart">'
        f"{axes}{''.join(lines)}{legend}"
        f"</svg>"
    )


def _heatmap(
    history: list[dict], good: str, node_ids: list[int], width: int = 860, row_h: int = 9
) -> str:
    if not history:
        return '<p class="empty-note">Нет данных.</p>'

    label_w = 34
    n_ticks = len(history)
    cell_w = (width - label_w) / n_ticks
    height = len(node_ids) * row_h + 6
    row_index = {node_id: i for i, node_id in enumerate(node_ids)}

    rects = []
    for col, snap in enumerate(history):
        cx = label_w + col * cell_w
        for node_id, snap_good in snap["shortages"]:
            if snap_good != good:
                continue
            row = row_index.get(node_id)
            if row is None:
                continue
            cy = row * row_h
            rects.append(
                f'<rect x="{cx:.1f}" y="{cy:.1f}" width="{cell_w + 0.6:.1f}" '
                f'height="{row_h:.1f}" fill="{GOOD_COLORS[good]}"/>'
            )

    labels = "".join(
        f'<text x="0" y="{i * row_h + row_h * 0.8:.1f}" class="rowlabel">N{node_id:02d}</text>'
        for i, node_id in enumerate(node_ids)
    )

    return (
        f'<svg viewBox="0 0 {width} {height}" class="heatmap">'
        f'<rect x="{label_w}" y="0" width="{width - label_w}" height="{height}" class="heatmap-bg"/>'
        f"{labels}{''.join(rects)}"
        f"</svg>"
    )


def _histogram_chart(histogram: dict[int, int], width: int = 860, height: int = 180, pad: int = 40) -> str:
    if not histogram:
        return '<p class="empty-note">Эпизодов дефицита не зафиксировано.</p>'

    lengths = sorted(histogram.keys())
    max_count = max(histogram.values())
    plot_w = width - 2 * pad
    plot_h = height - 2 * pad
    bar_w = plot_w / len(lengths)

    bars = []
    for i, length in enumerate(lengths):
        count = histogram[length]
        bar_h = (count / max_count) * plot_h if max_count else 0
        bx = pad + i * bar_w
        by = height - pad - bar_h
        bars.append(f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bar_w * 0.75:.1f}" height="{bar_h:.1f}" class="bar"/>')
        bars.append(
            f'<text x="{bx + bar_w * 0.4:.1f}" y="{height - pad + 12}" class="axislabel" text-anchor="middle">{length}</text>'
        )

    axis = f'<line x1="{pad}" y1="{height - pad}" x2="{width - pad}" y2="{height - pad}" stroke="#3a3d44"/>'

    return f'<svg viewBox="0 0 {width} {height}" class="chart">{axis}{"".join(bars)}</svg>'


def _edge_bars(
    edge_utilization: dict[int, float], edges: dict[int, object], top_n: int = 15,
    width: int = 860, row_h: int = 22,
) -> str:
    ranked = sorted(edge_utilization.items(), key=lambda kv: -kv[1])[:top_n]
    if not ranked:
        return '<p class="empty-note">Нет данных о перевозках.</p>'

    label_w = 100
    right_pad = 50
    height = len(ranked) * row_h + 6
    max_frac = max(frac for _, frac in ranked) or 1.0

    bars = []
    for i, (edge_id, frac) in enumerate(ranked):
        edge = edges[edge_id]
        by = i * row_h
        bar_w = (frac / max_frac) * (width - label_w - right_pad)
        bars.append(
            f'<text x="0" y="{by + row_h * 0.65:.1f}" class="rowlabel">N{edge.a:02d}-N{edge.b:02d}</text>'
        )
        bars.append(
            f'<rect x="{label_w}" y="{by:.1f}" width="{max(bar_w, 1):.1f}" '
            f'height="{row_h * 0.6:.1f}" class="bar"/>'
        )
        bars.append(
            f'<text x="{label_w + bar_w + 6:.1f}" y="{by + row_h * 0.65:.1f}" class="axislabel">'
            f"{frac * 100:.0f}%</text>"
        )

    return f'<svg viewBox="0 0 {width} {height}" class="chart">{"".join(bars)}</svg>'
