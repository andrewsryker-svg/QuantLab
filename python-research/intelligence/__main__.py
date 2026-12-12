"""Bounded ingestion and archive queries, runnable via python -m intelligence."""
import argparse
from datetime import date
import json
import sqlite3
import sys

from .federal_register import FederalRegister
from .storage import Archive


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default="data/intelligence.sqlite3")
    commands = parser.add_subparsers(dest="command", required=True)
    backfill = commands.add_parser("backfill")
    listing = commands.add_parser("list")
    for command in (backfill, listing):
        command.add_argument("--start", type=date.fromisoformat, required=command is backfill, default=date.min)
        command.add_argument("--end", type=date.fromisoformat, required=command is backfill, default=date.max)
    listing.add_argument("--limit", type=int, default=50)
    commands.add_parser("history").add_argument("event_id", type=int)
    commands.add_parser("identity-list")
    for name in ("identity-inspect", "identity-history", "confirm-existing",
                 "confirm-distinct", "keep-unresolved"):
        command = commands.add_parser(name)
        command.add_argument("observation_id", type=int)
        if name in ("confirm-existing", "confirm-distinct", "keep-unresolved"):
            command.add_argument("--rationale", required=True)
        if name == "confirm-existing":
            command.add_argument("document_id", type=int)
    args = parser.parse_args()
    try:
        with Archive(args.db) as archive:
            if args.command == "backfill":
                result = archive.ingest(FederalRegister(), args.start, args.end)
            elif args.command == "list":
                result = archive.list(args.start, args.end, args.limit)
            elif args.command == "history":
                result = archive.history(args.event_id)
            elif args.command == "identity-list":
                result = archive.identity_observations()
            elif args.command == "identity-inspect":
                rows = archive.identity_observations(args.observation_id)
                if not rows:
                    raise ValueError("Identity observation not found")
                result = rows[0]
            elif args.command == "identity-history":
                result = archive.identity_history(args.observation_id)
            else:
                outcome = {"confirm-existing": "existing", "confirm-distinct": "distinct",
                           "keep-unresolved": "unresolved"}[args.command]
                result = {"outcome": outcome, "document_id": archive.decide_identity(
                    args.observation_id, outcome, args.rationale, getattr(args, "document_id", None))}
        print(json.dumps(result, indent=2, ensure_ascii=False))
    except (ValueError, KeyError, TypeError, OSError, sqlite3.Error) as error:
        print(f"Intelligence archive: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
