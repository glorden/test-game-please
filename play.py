import argparse

from web.app import create_app, replace_session
from web.session import GameSession


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="world-sim: Этап 2 - игрок в браузере")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--port", type=int, default=5000)
    parser.add_argument("--node", type=int, default=0, help="стартовый узел до открытия / в браузере")
    args = parser.parse_args(argv)

    replace_session(GameSession(seed=args.seed, node_id=args.node))

    app = create_app()
    print(f"world-sim: http://127.0.0.1:{args.port}/")
    app.run(host="127.0.0.1", port=args.port, threaded=True, debug=False, use_reloader=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
