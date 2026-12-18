"""Operator commands for local memory. Running `remember` is the explicit opt-in."""

import argparse
import sys
from datetime import UTC, datetime
from pathlib import Path

from .. import emergency
from ..core.logging import configure_logging
from . import DEFAULT_DATABASE
from .store import (
    MAX_RESULTS,
    Embedder,
    EmbeddingUnavailable,
    MemoryRejected,
    MemoryStore,
    MemoryUnavailable,
    Origin,
    Record,
    Scope,
)


def _when(stamp: int | None) -> str:
    if stamp is None:
        return "until forgotten"
    return datetime.fromtimestamp(stamp, UTC).strftime("%Y-%m-%d %H:%M UTC")


def describe(record: Record) -> str:
    return (
        f"#{record.id} [{record.scope.value}] {record.text}\n"
        f"    from {record.origin.value} | saved {_when(record.created)} | "
        f"kept {_when(record.expires)} | version {record.app_version}"
    )


def _scope_choice(value: str) -> Scope:
    try:
        return Scope(value)
    except ValueError:
        raise argparse.ArgumentTypeError("use preference or task_history") from None


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(
        prog="python -m apps.backend.memory",
        description="Store, search and delete opt-in local memory.",
    )
    root.add_argument("--database", type=Path, default=DEFAULT_DATABASE, help=argparse.SUPPRESS)
    root.add_argument(
        "--no-semantic",
        action="store_true",
        help="Use only the full-text index. No text is sent to the local embedding model",
    )
    commands = root.add_subparsers(dest="command", required=True)

    remember = commands.add_parser(
        "remember", help="Save one preference you approve. Keep secrets out"
    )
    remember.add_argument("text")
    remember.add_argument("--days", type=int, help="Delete automatically after this many days")

    for name, help_text in (("list", "Show saved records"), ("search", "Find saved records")):
        command = commands.add_parser(name, help=help_text)
        if name == "search":
            command.add_argument("query")
            command.add_argument("-k", type=int, default=5, help=f"1 to {MAX_RESULTS} results")
        command.add_argument(
            "--scope", type=_scope_choice, action="append", help="Repeat to read several scopes"
        )

    forget = commands.add_parser("forget", help="Delete a record and its index entries")
    target = forget.add_mutually_exclusive_group(required=True)
    target.add_argument("id", nargs="?", type=int)
    target.add_argument("--all", type=_scope_choice, metavar="SCOPE")

    commands.add_parser("purge", help="Delete expired records now")
    commands.add_parser("index", help="Add missing vectors with the local embedding model")
    return root


def embedder(disabled: bool) -> Embedder | None:
    """The pinned local model when the backend extra is installed, else full-text only."""
    if disabled:
        return None
    try:
        from .embedding import OllamaEmbedder
    except ImportError:
        return None
    return OllamaEmbedder()


def run(arguments: list[str] | None = None) -> int:
    options = parser().parse_args(arguments)
    configure_logging("WARNING")
    if options.command in ("remember", "index") and emergency.active():
        print(emergency.MESSAGE, file=sys.stderr)
        return emergency.EXIT_STOPPED
    try:
        store = MemoryStore(options.database, embedder=embedder(options.no_semantic))
        scopes = getattr(options, "scope", None) or list(Scope)
        if options.command == "remember":
            record = store.remember(
                Scope.PREFERENCE,
                options.text,
                origin=Origin.OPERATOR,
                retention_days=options.days,
            )
            print(f"Remembered #{record.id}. Forget it with: forget {record.id}")
        elif options.command == "list":
            records = store.view(*scopes).list()
            print("\n".join(describe(record) for record in records) or "No saved records.")
        elif options.command == "search":
            if store.embedder is not None:
                try:
                    # Records saved while the model was unavailable, or by the agent panel.
                    store.index_missing()
                except EmbeddingUnavailable:
                    pass
            hits = store.view(*scopes).search(options.query, options.k)
            print(
                "\n".join(f"{describe(hit.record)} | {hit.method}" for hit in hits)
                or "No matching records."
            )
        elif options.command == "forget":
            if options.all is not None:
                count = store.view(options.all).forget_all()
                print(f"Forgot {count} {options.all.value} records and their index entries.")
            elif store.view(*Scope).forget(options.id):
                print(f"Forgot #{options.id} and its index entries.")
            else:
                print(f"No record #{options.id}.")
                return 1
        elif options.command == "index":
            if store.embedder is None:
                print("Semantic indexing is off or needs the backend extra.", file=sys.stderr)
                return 1
            try:
                count = store.index_missing(1000)
            except EmbeddingUnavailable:
                print("The local embedding model is unavailable.", file=sys.stderr)
                return 1
            print(f"Indexed {count} records.")
        else:
            print(f"Deleted {store.purge_expired()} expired records.")
    except MemoryRejected as exc:
        print(exc, file=sys.stderr)
        return 2
    except MemoryUnavailable as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(run())
