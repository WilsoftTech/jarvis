import asyncio
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from apps.backend.core.__main__ import check


def test_foundation_persists_only_last_valid_check():
    with TemporaryDirectory() as folder:
        config = Path(folder) / ".env"
        database = Path(folder) / "data" / "test.sqlite3"
        for version in ("1.0.0", "2.1.3"):
            config.write_text(f"APP_VERSION={version}\nAPP_NAME=SYNTHETIC", encoding="utf-8")
            asyncio.run(check(config, database))
        config.write_text("APP_PORT=0", encoding="utf-8")
        with pytest.raises(SystemExit, match="APP_PORT"):
            asyncio.run(check(config, database))
        with closing(sqlite3.connect(database)) as connection:
            rows = connection.execute("SELECT * FROM foundation_check").fetchall()
            assert len(rows) == 1
            assert rows[0][:2] == (1, "2.1.3")
            assert rows[0][2]
            assert "SYNTHETIC" not in str(rows)
