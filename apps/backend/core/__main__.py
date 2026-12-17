"""Run an explicit offline foundation check and retain its last successful result."""

import asyncio
import logging
import sqlite3
from contextlib import closing
from pathlib import Path

from .config import DEFAULT_FILE, load_settings
from .logging import configure_logging


def record_check(database: Path, version: str) -> None:
    database.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(database, timeout=3)) as connection, connection:
        connection.execute(
            "CREATE TABLE IF NOT EXISTS foundation_check "
            "(id INTEGER PRIMARY KEY CHECK (id = 1), version TEXT NOT NULL, checked_utc TEXT NOT NULL)"
        )
        connection.execute(
            "INSERT INTO foundation_check VALUES (1, ?, CURRENT_TIMESTAMP) "
            "ON CONFLICT(id) DO UPDATE SET version=excluded.version, checked_utc=excluded.checked_utc",
            (version,),
        )


async def check(env_file: Path, database: Path, *, console: bool = False) -> None:
    settings = load_settings(env_file)
    if console:
        configure_logging(settings.log_level)
    try:
        await asyncio.to_thread(record_check, database, settings.app_version)
    except (OSError, sqlite3.Error):
        raise SystemExit("Foundation check failed. Check local data directory access.") from None
    logging.getLogger("jarvis").info("foundation_checked")


if __name__ == "__main__":
    asyncio.run(
        check(DEFAULT_FILE, DEFAULT_FILE.parent / "data" / "foundation.sqlite3", console=True)
    )
