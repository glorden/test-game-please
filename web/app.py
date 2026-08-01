from flask import Flask, jsonify

from web.session import GameSession

_session: GameSession | None = None


def set_session(session: GameSession) -> None:
    global _session
    _session = session


def get_session() -> GameSession:
    if _session is None:
        raise RuntimeError("no active GameSession - call set_session() first")
    return _session


def create_app() -> Flask:
    app = Flask(__name__)

    @app.get("/api/state")
    def api_state():
        return jsonify(get_session().snapshot_for_api())

    return app
