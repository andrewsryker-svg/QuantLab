"""Bounded ingestion and archive queries, runnable via python -m intelligence."""
import argparse
from datetime import date
import json
import os
import sqlite3
import sys

from .federal_register import FederalRegister
from .storage import Archive
from .lifecycle import KINDS
from .providers import PROVIDERS
from .postgres import PostgresError
from .import_archive import import_sqlite


def _analysis_commands(commands):
    def command(name, handler):
        parser = commands.add_parser(name)
        parser.set_defaults(policy_handler=handler)
        return parser

    def process(archive, args):
        model = args.model or os.getenv("QUANTLAB_" + args.task.upper() + "_MODEL")
        if not model and args.provider != "mock":
            raise ValueError("Select a provider model")
        job = archive.enqueue_analysis(
            args.document_id, args.revision, provider=args.provider, model=model or "mock-v1",
            task=args.task, temperature=args.temperature, max_tokens=args.max_tokens,
            timeout_seconds=args.timeout, max_attempts=args.max_attempts, pricing=args.pricing)
        if not args.enqueue_only:
            archive.process_analysis(job_id=job)
        result = archive.analysis_jobs(job)[0]
        if result["status"] in ("retryable", "failed"):
            raise ValueError(f'Job {job} {result["status"]}: {result["error"]}')
        return result

    parser = command("ai-process", process)
    parser.add_argument("document_id", type=int)
    parser.add_argument("--revision", type=int)
    parser.add_argument("--provider", choices=PROVIDERS, default="mock")
    parser.add_argument("--task", choices=("extract", "compare"), default="extract")
    parser.add_argument("--model")
    parser.add_argument("--temperature", type=float, default=0)
    parser.add_argument("--max-tokens", type=int, default=1200)
    parser.add_argument("--timeout", type=float, default=30)
    parser.add_argument("--max-attempts", type=int, default=3)
    parser.add_argument("--pricing", type=float, nargs=2, metavar=("INPUT_USD_PER_M", "OUTPUT_USD_PER_M"))
    parser.add_argument("--enqueue-only", action="store_true")
    command("ai-worker-once", lambda a, _: a.process_analysis())
    command("ai-jobs", lambda a, _: a.analysis_jobs())
    command("ai-job", lambda a, x: a.analysis_jobs(x.job_id)).add_argument("job_id", type=int)
    retry = command("ai-retry", lambda a, x: a.retry_analysis(x.job_id, interrupted=x.interrupted))
    retry.add_argument("job_id", type=int)
    retry.add_argument("--interrupted", action="store_true",
                       help="Recover a running job after verifying its worker has stopped")
    command("ai-list", lambda a, x: a.analyses(pending=x.pending)).add_argument("--pending", action="store_true")
    command("ai-inspect", lambda a, x: a.analyses(x.analysis_id)).add_argument("analysis_id", type=int)

    def review(archive, args):
        correction = None
        if args.correction:
            with open(args.correction, encoding="utf-8") as file:
                correction = json.load(file)
        return archive.review_analysis(args.analysis_id, args.outcome, args.reviewer,
                                       args.rationale, correction=correction)

    parser = command("ai-review", review)
    parser.add_argument("analysis_id", type=int)
    parser.add_argument("outcome", choices=("approved", "rejected", "corrected"))
    parser.add_argument("--reviewer", required=True)
    parser.add_argument("--rationale", required=True)
    parser.add_argument("--correction", help="Path to replacement structured JSON")
    command("ai-usage", lambda a, _: a.analysis_usage())
    for name in ("archive-search", "archive-ask"):
        parser = command(name, lambda a, x: a.research(x.question, x.limit))
        parser.add_argument("question")
        parser.add_argument("--limit", type=int, default=10)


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
    parser.add_argument("--backend", choices=("sqlite", "postgres"),
                        default=os.getenv("QUANTLAB_ARCHIVE_BACKEND", "sqlite"))
    commands = parser.add_subparsers(dest="command", required=True)
    importer = commands.add_parser("import-sqlite", help="Import or verify a SQLite v3 snapshot")
    importer.add_argument("source")
    importer.add_argument("--verify-only", action="store_true")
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
    _analysis_commands(commands)
    args = parser.parse_args()
    try:
        if args.backend not in ("sqlite", "postgres"):
            raise ValueError("QUANTLAB_ARCHIVE_BACKEND must be sqlite or postgres")
        dsn = os.getenv("QUANTLAB_POSTGRES_DSN") if args.backend == "postgres" else None
        if args.backend == "postgres" and not dsn:
            raise ValueError("Set QUANTLAB_POSTGRES_DSN for PostgreSQL")
        if args.command == "import-sqlite" and not dsn:
            raise ValueError("Use --backend postgres for import-sqlite")
        with Archive(args.db, postgres_dsn=dsn) as archive:
            if args.command == "import-sqlite":
                result = import_sqlite(args.source, archive, verify_only=args.verify_only)
            elif hasattr(args, "policy_handler"):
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
    except (ValueError, KeyError, TypeError, OSError, sqlite3.Error, PostgresError) as error:
        print(f"Intelligence archive: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
