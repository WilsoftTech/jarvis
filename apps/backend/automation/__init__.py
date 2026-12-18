"""Opt-in background automation: scheduled jobs, triggers, notifications and quiet hours."""

from ..core.config import DEFAULT_FILE

DATA = DEFAULT_FILE.parent / "data"
DEFAULT_DATABASE = DATA / "automation.sqlite3"
DEFAULT_LOCK = DATA / "automation.lock"
