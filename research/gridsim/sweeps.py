from __future__ import annotations

import argparse
import json

from .sweep import SweepManager


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="gridsim sweep")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run")
    run.add_argument("sweep_id", type=int)
    run.add_argument("--workers", type=int, default=1)
    purge = sub.add_parser("purge")
    purge.add_argument("sweep_id", type=int)
    summary = sub.add_parser("summary")
    summary.add_argument("sweep_id", nargs="?", type=int)
    summary.add_argument("--executor", type=int)
    summary.add_argument("--sort", default="net_pnl")
    summary.add_argument("--limit", type=int)
    sub.add_parser("list")
    args = parser.parse_args(argv)
    manager = SweepManager()
    if args.command == "run":
        print(json.dumps(manager.run(args.sweep_id, args.workers), indent=2, default=str))
    elif args.command == "purge":
        print(json.dumps(manager.purge(args.sweep_id), indent=2, default=str))
    elif args.command == "summary":
        print(json.dumps(manager.summary(args.sweep_id, args.executor, args.sort, args.limit), indent=2, default=str))
    elif args.command == "list":
        print(json.dumps(manager.list(), indent=2, default=str))


if __name__ == "__main__":
    main()
