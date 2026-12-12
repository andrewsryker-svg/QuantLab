"""Bounded ingestion and archive queries, runnable via python -m intelligence."""
import argparse
from datetime import date
import json
import sqlite3
import sys

from .federal_register import FederalRegister
from .storage import Archive
from .lifecycle import KINDS


def _policy_commands(commands):
    """Bind local commands to the archive service."""
    def command(name, handler):
        parser = commands.add_parser(name)
        parser.set_defaults(policy_handler=handler)
        return parser

    command("matter-list", lambda a, _: a.matters())
    for name, handler in (("matter-inspect", lambda a, x: a.timeline(x.matter_id)),
                          ("matter-timeline", lambda a, x: a.timeline(x.matter_id))):
        command(name, handler).add_argument("matter_id", type=int)
    create = command("matter-create", lambda a, x: a.save_matter(
        x.title, description=x.description, category=x.category, organizations=x.organization,
        jurisdiction=x.jurisdiction, status=x.status, provenance={"rationale": x.rationale}))
    create.add_argument("title")
    for field in ("description", "category", "jurisdiction", "status", "rationale"):
        create.add_argument("--" + field)
    create.add_argument("--organization", action="append", default=[])
    attach = command("matter-associate", lambda a, x: a.associate_matter(
        x.matter_id, x.member_id, x.rationale, event=x.event))
    attach.add_argument("matter_id", type=int)
    attach.add_argument("member_id", type=int)
    attach.add_argument("--event", action="store_true")
    attach.add_argument("--rationale", required=True)
    command("relationship-list", lambda a, _: a.relationships())
    command("relationship-inspect", lambda a, x: {
        "relationship": a.relationships(x.relationship_id),
        "reviews": a.relationship_history(x.relationship_id),
    }).add_argument("relationship_id", type=int)
    add = command("relationship-suggest", lambda a, x: a.add_relationship(
        x.source_id, x.target_id, x.kind, x.evidence))
    add.add_argument("source_id", type=int)
    add.add_argument("target_id", type=int)
    add.add_argument("kind", choices=KINDS)
    add.add_argument("--evidence", required=True)
    review = command("relationship-review", lambda a, x: a.review_relationship(
        x.relationship_id, x.outcome, x.rationale, x.reviewer))
    review.add_argument("relationship_id", type=int)
    review.add_argument("outcome", choices=("confirmed", "rejected"))
    review.add_argument("--rationale", required=True)
    review.add_argument("--reviewer", required=True)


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
    _policy_commands(commands)
    args = parser.parse_args()
    try:
        with Archive(args.db) as archive:
            if hasattr(args, "policy_handler"):
                result = args.policy_handler(archive, args)
            elif args.command == "backfill":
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
