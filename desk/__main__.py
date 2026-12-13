"""Command line: python -m desk {serve,demo,reset,eval}."""

import argparse
import json
import logging

from .config import Settings


def main(argv=None):
    p = argparse.ArgumentParser(prog="desk", description="Autonomous Engineering Desk")
    sub = p.add_subparsers(dest="cmd")
    s = sub.add_parser("serve", help="run the web UI and API (default)")
    s.add_argument("--port", type=int)
    d = sub.add_parser("demo", help="run a scenario and print the resulting request")
    d.add_argument("name")
    sub.add_parser("reset", help="delete the local event database")
    e = sub.add_parser("eval", help="run evals/cases.json and print a scorecard (exit 1 below baseline)")
    e.add_argument("--cases")
    e.add_argument("--baseline")
    e.add_argument("--llm", action="store_true", help="allow the optional LLM layer (needs ANTHROPIC_API_KEY)")
    e.add_argument("--json", action="store_true")
    args = p.parse_args(argv)
    settings = Settings.from_env()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

    if args.cmd == "eval":
        from .app import evals

        raise SystemExit(evals.main(args.cases, args.baseline, args.llm, args.json))
    if args.cmd == "reset":
        settings.db_path.unlink(missing_ok=True)
        print(f"Removed {settings.db_path}")
    elif args.cmd == "demo":
        from .app import demos
        from .app.service import Desk

        r = demos.run(Desk(settings.db_path, settings.target), args.name)
        print(json.dumps({k: r[k] for k in ("id", "kind", "state")}, indent=2))
    else:
        from dataclasses import replace

        from .api.server import create_server

        if getattr(args, "port", None):
            settings = replace(settings, port=args.port)
        server = create_server(settings)
        print(f"Autonomous Engineering Desk: http://{settings.host}:{settings.port}")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
