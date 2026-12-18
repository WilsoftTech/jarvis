"""Opt-in local memory with scoped retrieval, provenance, retention and deletion."""

from ..core.config import DEFAULT_FILE

DEFAULT_DATABASE = DEFAULT_FILE.parent / "data" / "memory.sqlite3"
