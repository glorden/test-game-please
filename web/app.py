import json
import threading

from flask import Flask, jsonify, redirect, render_template, request, url_for

from sim.generate import SimParams, generate_world
from sim.routes import build_adjacency, count_neighbor_producers, has_backup_route
from web.report import build_report
from web.scoring import GOODS
from web.session import GameSession

# M5: same Russian enterprise labels the in-game dashboard uses (web/static/app.js).
ENTERPRISE_LABELS = {"mine": "Шахта", "refinery": "Завод", "metallurgy": "Металлургия", "farm": "Ферма"}

# kind -> good it produces, reusing the same colors report.py/render_html.py already use for goods.
KIND_GOOD = {"mine": "raw", "refinery": "fuel", "metallurgy": "metal", "farm": "food"}
GOOD_COLORS = {"raw": "#9a9a9a", "fuel": "#e0a030", "metal": "#5a9fd4", "food": "#6abf69"}
GOOD_LETTERS = {"raw": "С", "fuel": "Т", "metal": "М", "food": "Е"}

_session: GameSession | None = None
_session_lock = threading.Lock()


def get_session() -> GameSession | None:
    with _session_lock:
        return _session


def replace_session(new_session: GameSession) -> None:
    global _session
    with _session_lock:
        old, _session = _session, new_session
    if old is not None:
        old.stop()
    new_session.start()


def create_app() -> Flask:
    app = Flask(__name__)
    app.config["TEMPLATES_AUTO_RELOAD"] = True

    @app.get("/")
    def index():
        seed = request.args.get("seed", default=1, type=int)
        world = generate_world(SimParams(seed=seed))
        adjacency = build_adjacency(world.edges)

        # M5: facts from the model, not a difficulty score - see HYPOTHESES.md's
        # "Этап 2" node-picker finding (some nodes are a trivial 100%-healthy
        # walk, others are near-constant crisis, and the player had no way to
        # tell in advance).
        nodes = []
        for n in sorted(world.nodes.values(), key=lambda n: n.id):
            kinds = sorted({world.enterprises[eid].kind for eid in n.enterprise_ids})
            nodes.append(
                {
                    "id": n.id,
                    "name": n.name,
                    "state_id": n.state_id,
                    "state_name": world.states[n.state_id].name if n.state_id is not None else None,
                    "population": n.population,
                    "produces": [ENTERPRISE_LABELS.get(k, k) for k in kinds],
                    "distance_to_front": n.distance_to_front,
                    "has_local_food": "farm" in kinds,
                    "has_local_fuel": "refinery" in kinds,
                    "food_neighbors": count_neighbor_producers(world, n.id, adjacency, "farm"),
                    "fuel_neighbors": count_neighbor_producers(world, n.id, adjacency, "refinery"),
                    "has_backup_route": has_backup_route(world.edges, adjacency, n.id),
                }
            )
        return render_template("index.html", seed=seed, nodes=nodes)

    @app.get("/map")
    def world_map():
        seed = request.args.get("seed", default=1, type=int)
        world = generate_world(SimParams(seed=seed))
        front_set = set(world.front_edges)

        nodes = []
        for n in sorted(world.nodes.values(), key=lambda n: n.id):
            kinds = sorted({world.enterprises[eid].kind for eid in n.enterprise_ids})
            is_capital = any(s.capital_node == n.id for s in world.states.values())
            nodes.append(
                {
                    "id": n.id,
                    "name": n.name,
                    "population": n.population,
                    "state_id": n.state_id,
                    "state_name": world.states[n.state_id].name if n.state_id is not None else None,
                    "is_capital": is_capital,
                    "kinds": kinds,
                    "distance_to_front": n.distance_to_front,
                }
            )
        edges = [
            {"id": e.id, "a": e.a, "b": e.b, "is_front": e.id in front_set}
            for e in world.edges.values()
        ]
        data = {"nodes": nodes, "edges": edges}
        return render_template(
            "map.html",
            seed=seed,
            data_json=json.dumps(data, ensure_ascii=False),
            kind_good=KIND_GOOD,
            good_colors=GOOD_COLORS,
            good_letters=GOOD_LETTERS,
            enterprise_labels=ENTERPRISE_LABELS,
        )

    @app.post("/new-game")
    def new_game():
        seed = request.form.get("seed", type=int)
        node_id = request.form.get("node_id", type=int)
        if seed is None or node_id is None:
            return jsonify(error="seed and node_id are required"), 400
        candidate = GameSession(seed=seed, node_id=node_id)
        if node_id not in candidate.world.nodes:
            return jsonify(error="unknown node_id for this seed"), 400
        replace_session(candidate)
        return redirect(url_for("game"))

    @app.get("/game")
    def game():
        session = get_session()
        if session is None:
            return redirect(url_for("index"))
        return render_template("game.html", state=session.snapshot_for_api())

    @app.get("/report")
    def report():
        session = get_session()
        if session is None:
            return redirect(url_for("index"))
        return render_template("report.html", report=build_report(session))

    @app.get("/api/state")
    def api_state():
        session = get_session()
        if session is None:
            return jsonify(error="no active game"), 404
        return jsonify(session.snapshot_for_api())

    @app.post("/api/policy/hoard")
    def api_policy_hoard():
        data = request.get_json(silent=True) or {}
        good = data.get("good")
        if good not in GOODS:
            return jsonify(error=f"unknown good {good!r}, expected one of {GOODS}"), 400
        get_session().set_policy_hoard(good, bool(data.get("hoard")))
        return jsonify(ok=True)

    @app.post("/api/policy/rush")
    def api_policy_rush():
        data = request.get_json(silent=True) or {}
        good = data.get("good")
        if good not in GOODS:
            return jsonify(error=f"unknown good {good!r}, expected one of {GOODS}"), 400
        get_session().set_policy_rush(good, bool(data.get("rush")))
        return jsonify(ok=True)

    @app.post("/api/policy/priority")
    def api_policy_priority():
        data = request.get_json(silent=True) or {}
        ordered_ids = data.get("ordered_ids")
        if not isinstance(ordered_ids, list) or not all(isinstance(x, int) for x in ordered_ids):
            return jsonify(error="ordered_ids must be a list of integers"), 400
        try:
            get_session().set_enterprise_priority(ordered_ids)
        except ValueError as exc:
            return jsonify(error=str(exc)), 400
        return jsonify(ok=True)

    @app.post("/api/control/pause")
    def api_control_pause():
        data = request.get_json(silent=True) or {}
        get_session().set_paused(bool(data.get("paused", True)))
        return jsonify(ok=True)

    @app.post("/api/control/speed")
    def api_control_speed():
        data = request.get_json(silent=True) or {}
        speed = data.get("speed")
        if speed not in (1, 2, 4):
            return jsonify(error="speed must be 1, 2, or 4"), 400
        get_session().set_speed(speed)
        return jsonify(ok=True)

    @app.post("/api/control/step")
    def api_control_step():
        get_session().step()
        return jsonify(ok=True)

    return app
