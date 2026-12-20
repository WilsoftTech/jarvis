"""SQLite memory store. Optional NumPy prefilter for large semantic searches.

Durable records are opt-in, immutable and carry owner, scope, provenance and retention
metadata. A full-text index and an optional vector index are derived from each record.
Triggers delete both with their source. Reads filter by owner, scope and expiry in the same
statement that selects candidates, so out-of-scope records are never returned and never
enter a ranked list. BM25 term weights still use statistics from the whole local index.
"""

import logging
import math
import re
import sqlite3
import time
from array import array
from collections.abc import Callable, Iterator, Sequence
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Protocol

from ..version import VERSION

SCHEMA_VERSION = 1
DEFAULT_OWNER = "operator"
MAX_TEXT = 500
MAX_QUERY = 200
MAX_TERMS = 16
MAX_RECORDS = 10_000
MAX_RESULTS = 20
MAX_LIST = 200
MAX_DIMS = 4096
# Qwen3 embeddings keep their meaning when shortened. 512 halves the scan. See Phase 14.
VECTOR_DIMS = 512
MAX_RETENTION_DAYS = 3650
CANDIDATES = 50
RRF_K = 60
# Chosen from scripts/eval_memory.py with the pinned embedding model. See Phase 11.
SIMILARITY_FLOOR = 0.45
DAY = 86_400
log = logging.getLogger("jarvis")


class Scope(StrEnum):
    PREFERENCE = "preference"
    TASK_HISTORY = "task_history"


class Origin(StrEnum):
    OPERATOR = "operator_entry"
    AGENT_TASK = "agent_task"


# Provenance must match the scope it writes to. Model output has no origin.
ORIGINS = {Scope.PREFERENCE: Origin.OPERATOR, Scope.TASK_HISTORY: Origin.AGENT_TASK}
RETENTION = {Scope.PREFERENCE: None, Scope.TASK_HISTORY: 90}


class MemoryRejected(ValueError):
    """The request was refused. The message is safe to show and never echoes input."""


class MemoryUnavailable(Exception):
    """The local store could not be opened, read or written."""


class EmbeddingUnavailable(Exception):
    """An embedder could not produce vectors. Retrieval falls back to the lexical index."""


class Embedder(Protocol):
    """Embeds stored text. An optional `embed_query(query)` embeds search queries."""

    model: str

    def embed(self, texts: Sequence[str]) -> list[Sequence[float]]: ...


@dataclass(frozen=True)
class Record:
    id: int
    owner: str
    scope: Scope
    origin: Origin
    text: str = field(repr=False)
    created: int
    expires: int | None
    app_version: str


@dataclass(frozen=True)
class Hit:
    record: Record
    score: float
    method: str


_OWNER = re.compile(r"[a-z0-9][a-z0-9_.-]{0,63}")
_VERSION = re.compile(r"\d+\.\d+\.\d+")
_SECRET = re.compile(
    r"(?i)(\b(pass(word|wd|phrase)?|pwd|secret|api[ _-]?key|access[ _-]?key|token|pin|otp)\b"
    r"\s*(is\s*)?[:=]"
    r"|-----BEGIN|\bsk-[a-z0-9_-]{16,}|\bAKIA[0-9A-Z]{16}\b|\bgh[pousr]_[a-z0-9]{20,}"
    r"|\bxox[abprs]-|\beyJ[a-z0-9_-]{10,}\.)"
)
_CARD = re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")
_LONG_TOKEN = re.compile(r"\S{32,}")
_WORD = re.compile(r"\w+")
# Question words and pronouns match almost every record and only add noise to full-text.
STOPWORDS = frozenset(
    "a an and are as at be by can could did do does for from how i in is it me my of on or "  # noqa: SIM905
    "our should so that the to was we were what when where which who why will with would "
    "you your".split()
)

_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS memory_meta (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    schema_version INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS memory_record (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner TEXT NOT NULL,
    scope TEXT NOT NULL CHECK (scope IN ('preference', 'task_history')),
    origin TEXT NOT NULL CHECK (origin IN ('operator_entry', 'agent_task')),
    approved INTEGER NOT NULL CHECK (approved = 1),
    text TEXT NOT NULL CHECK (length(text) BETWEEN 1 AND {MAX_TEXT}),
    created INTEGER NOT NULL,
    expires INTEGER CHECK (expires IS NULL OR expires > created),
    app_version TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS memory_record_scope ON memory_record (owner, scope, expires);
CREATE VIRTUAL TABLE IF NOT EXISTS memory_lexical
    USING fts5(text, tokenize = 'porter unicode61 remove_diacritics 2');
CREATE TABLE IF NOT EXISTS memory_vector (
    record_id INTEGER PRIMARY KEY REFERENCES memory_record (id) ON DELETE CASCADE,
    model TEXT NOT NULL,
    dims INTEGER NOT NULL CHECK (dims BETWEEN 1 AND {MAX_DIMS}),
    vector BLOB NOT NULL CHECK (length(vector) = dims * 4)
);
CREATE TRIGGER IF NOT EXISTS memory_record_indexed AFTER INSERT ON memory_record BEGIN
    INSERT INTO memory_lexical (rowid, text) VALUES (new.id, new.text);
END;
CREATE TRIGGER IF NOT EXISTS memory_record_removed AFTER DELETE ON memory_record BEGIN
    DELETE FROM memory_lexical WHERE rowid = old.id;
    DELETE FROM memory_vector WHERE record_id = old.id;
END;
CREATE TRIGGER IF NOT EXISTS memory_record_frozen BEFORE UPDATE ON memory_record BEGIN
    SELECT RAISE(ABORT, 'memory records are immutable');
END;
"""


def validate_text(text: object) -> str:
    if type(text) is not str:
        raise MemoryRejected("Enter text to remember")
    text = " ".join(text.split())
    if not 1 <= len(text) <= MAX_TEXT or not text.isprintable():
        raise MemoryRejected(f"Enter 1 to {MAX_TEXT} printable characters")
    if _SECRET.search(text) or _CARD.search(text) or _LONG_TOKEN.search(text):
        raise MemoryRejected("This looks like a credential or account number. It was not saved")
    return text


def query_terms(query: object) -> list[str]:
    if type(query) is not str or not 1 <= len(query) <= MAX_QUERY or not query.isprintable():
        raise MemoryRejected(f"Enter a query of 1 to {MAX_QUERY} printable characters")
    words = _WORD.findall(query.lower())
    terms = [word for word in dict.fromkeys(words) if word not in STOPWORDS]
    return terms[:MAX_TERMS]


def _scopes(scopes: Sequence[Scope | str]) -> frozenset[Scope]:
    try:
        allowed = frozenset(Scope(scope) for scope in scopes)
    except ValueError:
        raise MemoryRejected("Unknown memory scope") from None
    if not allowed:
        raise MemoryRejected("Choose at least one memory scope")
    return allowed


def _vector(values: Sequence[float], dims: int | None = None) -> array:
    try:
        vector = array("f", values)
    except (TypeError, OverflowError):
        raise EmbeddingUnavailable from None
    if not 1 <= len(vector) <= MAX_DIMS or (dims is not None and len(vector) != dims):
        raise EmbeddingUnavailable
    if not all(math.isfinite(value) for value in vector):
        raise EmbeddingUnavailable
    return _shorten(vector)


def _shorten(vector: array) -> array:
    """Keep the leading VECTOR_DIMS values and renormalize to unit length."""
    vector = vector[:VECTOR_DIMS]
    norm = math.sqrt(sum(value * value for value in vector))
    if norm == 0 or not math.isfinite(norm):
        raise EmbeddingUnavailable
    return array("f", (value / norm for value in vector))


def _scores(rows: sqlite3.Cursor, target: list[float], floor: float) -> dict[int, float]:
    """Batch only the already scoped rows. Keep the original exact score and cutoff."""
    batch = rows.fetchmany(512)
    np = None
    if len(batch) == 512:
        try:
            import numpy as np
        except ImportError:
            pass
    vector = array("f")
    scores = {}
    while batch:
        candidates = batch
        if np is not None:
            packed = b"".join(blob for _, blob in batch)
            matrix = np.frombuffer(packed, dtype=np.float32).reshape(len(batch), len(target))
            # Normalized vectors have sum(abs(products)) <= ~1. For <=512 terms
            # the float64 rounding error is well below this conservative margin.
            dots = np.einsum("ij,j->i", matrix, target, dtype=np.float64)
            candidates = [batch[i] for i in np.flatnonzero(dots >= floor - 1e-10)]
        for record_id, blob in candidates:
            del vector[:]
            vector.frombytes(blob)
            similarity = math.sumprod(target, vector)
            if similarity >= floor:
                scores[record_id] = similarity
        batch = rows.fetchmany(512)
    return scores


class MemoryStore:
    """One local file. Records are added and deleted, never edited."""

    def __init__(
        self,
        path: Path,
        *,
        owner: str = DEFAULT_OWNER,
        embedder: Embedder | None = None,
        similarity_floor: float = SIMILARITY_FLOOR,
        app_version: str = VERSION,
        clock: Callable[[], float] = time.time,
    ) -> None:
        if type(owner) is not str or not _OWNER.fullmatch(owner):
            raise MemoryRejected("Invalid memory owner")
        if type(app_version) is not str or not _VERSION.fullmatch(app_version):
            raise MemoryRejected("Invalid application version")
        if embedder is not None and (
            type(getattr(embedder, "model", None)) is not str or not 1 <= len(embedder.model) <= 128
        ):
            raise MemoryRejected("Invalid embedding model name")
        if type(similarity_floor) is not float or not -1.0 <= similarity_floor <= 1.0:
            raise MemoryRejected("Similarity floor must be between -1 and 1")
        if sqlite3.sqlite_version_info < (3, 44):
            raise MemoryUnavailable("SQLite 3.44 or later is required for secure FTS deletion")
        self.path = Path(path)
        self.owner = owner
        self.embedder = embedder
        self.similarity_floor = similarity_floor
        self.app_version = app_version
        self.clock = clock
        with self._session() as connection:
            row = connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'memory_meta'"
            ).fetchone()
            if row:
                version = connection.execute(
                    "SELECT schema_version FROM memory_meta WHERE id = 1"
                ).fetchone()
                if version is None or version[0] != SCHEMA_VERSION:
                    raise MemoryUnavailable("Unsupported memory schema")
            connection.executescript("BEGIN;" + _SCHEMA + "COMMIT;")
            connection.execute("INSERT OR IGNORE INTO memory_meta VALUES (1, ?)", (SCHEMA_VERSION,))
            # Remove deleted tokens from index pages instead of leaving tombstones.
            connection.execute(
                "INSERT INTO memory_lexical (memory_lexical, rank) VALUES ('secure-delete', 1)"
            )
            self._shorten_vectors(connection)
        self.purge_expired()

    @staticmethod
    def _shorten_vectors(connection: sqlite3.Connection) -> None:
        """Shorten vectors stored before Phase 14 in place. The model is not needed."""
        rows = connection.execute(
            "SELECT record_id, vector FROM memory_vector WHERE dims > ?", (VECTOR_DIMS,)
        ).fetchall()
        for record_id, blob in rows:
            vector = array("f")
            vector.frombytes(blob)
            try:
                short = _shorten(vector)
            except EmbeddingUnavailable:
                # Unusable after shortening. The record stays searchable by text.
                connection.execute("DELETE FROM memory_vector WHERE record_id = ?", (record_id,))
                continue
            connection.execute(
                "UPDATE memory_vector SET dims = ?, vector = ? WHERE record_id = ?",
                (len(short), short.tobytes(), record_id),
            )

    @contextmanager
    def _session(self) -> Iterator[sqlite3.Connection]:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(self.path, timeout=3)) as connection:
                connection.execute("PRAGMA secure_delete = ON")
                connection.execute("PRAGMA foreign_keys = ON")
                connection.execute("PRAGMA journal_mode = DELETE")
                with connection:
                    yield connection
        except sqlite3.Error:
            raise MemoryUnavailable("Memory store unavailable") from None
        except OSError:
            raise MemoryUnavailable("Cannot open the local memory file") from None

    def _now(self) -> int:
        return int(self.clock())

    def _embed(self, texts: Sequence[str]) -> list[array]:
        if self.embedder is None:
            raise EmbeddingUnavailable
        try:
            vectors = self.embedder.embed(list(texts))
        except EmbeddingUnavailable:
            raise
        except Exception:  # noqa: BLE001 - an embedder is an untrusted adapter
            raise EmbeddingUnavailable from None
        if not isinstance(vectors, list) or len(vectors) != len(texts):
            raise EmbeddingUnavailable
        first = _vector(vectors[0])
        return [first, *(_vector(item, len(first)) for item in vectors[1:])]

    def _embed_query(self, query: str) -> array:
        method = getattr(self.embedder, "embed_query", None)
        if method is None:
            return self._embed([query])[0]
        try:
            return _vector(method(query))
        except EmbeddingUnavailable:
            raise
        except Exception:  # noqa: BLE001 - an embedder is an untrusted adapter
            raise EmbeddingUnavailable from None

    def remember(
        self,
        scope: Scope | str,
        text: str,
        *,
        origin: Origin | str,
        retention_days: int | None | str = "default",
    ) -> Record:
        """Store one approved record. The caller is the explicit opt-in."""
        (scope,) = _scopes([scope])
        try:
            origin = Origin(origin)
        except ValueError:
            raise MemoryRejected("Unknown memory origin") from None
        if ORIGINS[scope] is not origin:
            raise MemoryRejected("This origin cannot write to that scope")
        if retention_days == "default":
            retention_days = RETENTION[scope]
        if retention_days is not None and (
            type(retention_days) is not int or not 1 <= retention_days <= MAX_RETENTION_DAYS
        ):
            raise MemoryRejected(f"Retention must be 1 to {MAX_RETENTION_DAYS} days")
        text = validate_text(text)
        vector = None
        if self.embedder is not None:
            try:
                (vector,) = self._embed([text])
            except EmbeddingUnavailable:
                vector = None  # The record stays searchable lexically. Index later.
        created = self._now()
        expires = None if retention_days is None else created + retention_days * DAY
        with self._session() as connection:
            (count,) = connection.execute(
                "SELECT count(*) FROM memory_record WHERE owner = ?", (self.owner,)
            ).fetchone()
            if count >= MAX_RECORDS:
                raise MemoryRejected("Memory is full. Forget older records first")
            cursor = connection.execute(
                "INSERT INTO memory_record "
                "(owner, scope, origin, approved, text, created, expires, app_version) "
                "VALUES (?, ?, ?, 1, ?, ?, ?, ?)",
                (self.owner, scope.value, origin.value, text, created, expires, self.app_version),
            )
            record = Record(
                cursor.lastrowid,
                self.owner,
                scope,
                origin,
                text,
                created,
                expires,
                self.app_version,
            )
            if vector is not None:
                self._store_vector(connection, record.id, vector)
        log.info("memory_recorded")
        return record

    def _store_vector(self, connection: sqlite3.Connection, record_id: int, vector: array) -> None:
        assert self.embedder is not None
        connection.execute(
            "INSERT OR REPLACE INTO memory_vector VALUES (?, ?, ?, ?)",
            (record_id, self.embedder.model, len(vector), vector.tobytes()),
        )

    def index_missing(self, limit: int = 100) -> int:
        """Add vectors for this owner's records that lack one for the current model."""
        if self.embedder is None:
            return 0
        with self._session() as connection:
            rows = connection.execute(
                "SELECT r.id, r.text FROM memory_record r LEFT JOIN memory_vector v "
                "ON v.record_id = r.id AND v.model = ? WHERE r.owner = ? AND v.record_id IS NULL "
                "ORDER BY r.id LIMIT ?",
                (self.embedder.model, self.owner, max(1, min(limit, 1000))),
            ).fetchall()
        if not rows:
            return 0
        vectors = self._embed([text for _, text in rows])
        with self._session() as connection:
            for (record_id, _), vector in zip(rows, vectors, strict=True):
                # The record may have been forgotten while vectors were computed.
                exists = connection.execute(
                    "SELECT 1 FROM memory_record WHERE id = ?", (record_id,)
                ).fetchone()
                if exists:
                    self._store_vector(connection, record_id, vector)
        return len(rows)

    def view(self, *scopes: Scope | str) -> "MemoryView":
        return MemoryView(self, _scopes(scopes))

    def purge_expired(self) -> int:
        with self._session() as connection:
            removed = connection.execute(
                "DELETE FROM memory_record WHERE expires IS NOT NULL AND expires <= ?",
                (self._now(),),
            ).rowcount
        if removed:
            log.info("memory_purged")
        return removed

    def orphans(self) -> int:
        """Derived entries whose source record no longer exists. Should always be zero."""
        with self._session() as connection:
            (lexical,) = connection.execute(
                "SELECT count(*) FROM memory_lexical WHERE rowid NOT IN (SELECT id FROM memory_record)"
            ).fetchone()
            (vectors,) = connection.execute(
                "SELECT count(*) FROM memory_vector "
                "WHERE record_id NOT IN (SELECT id FROM memory_record)"
            ).fetchone()
        return lexical + vectors

    def derived(self, record_id: int) -> tuple[int, int]:
        """Count lexical and vector entries for one record, regardless of owner."""
        with self._session() as connection:
            (lexical,) = connection.execute(
                "SELECT count(*) FROM memory_lexical WHERE rowid = ?", (record_id,)
            ).fetchone()
            (vectors,) = connection.execute(
                "SELECT count(*) FROM memory_vector WHERE record_id = ?", (record_id,)
            ).fetchone()
        return lexical, vectors


_COLUMNS = "r.id, r.owner, r.scope, r.origin, r.text, r.created, r.expires, r.app_version"


def _record(row: tuple) -> Record:
    return Record(row[0], row[1], Scope(row[2]), Origin(row[3]), *row[4:8])


class MemoryView:
    """Read and delete access limited to one owner and a fixed set of scopes."""

    def __init__(self, store: MemoryStore, scopes: frozenset[Scope]) -> None:
        self._store = store
        self.scopes = scopes

    def _filter(self) -> tuple[str, list]:
        marks = ", ".join("?" for _ in self.scopes)
        clause = f"r.owner = ? AND r.scope IN ({marks}) AND (r.expires IS NULL OR r.expires > ?)"
        return clause, [
            self._store.owner,
            *sorted(scope.value for scope in self.scopes),
            self._store._now(),
        ]

    def list(self, limit: int = 50) -> list[Record]:
        if type(limit) is not int or not 1 <= limit <= MAX_LIST:
            raise MemoryRejected(f"Limit must be 1 to {MAX_LIST}")
        clause, params = self._filter()
        with self._store._session() as connection:
            rows = connection.execute(
                f"SELECT {_COLUMNS} FROM memory_record r WHERE {clause} ORDER BY r.id DESC LIMIT ?",
                (*params, limit),
            ).fetchall()
        return [_record(row) for row in rows]

    def get(self, record_id: int) -> Record | None:
        if type(record_id) is not int or record_id < 1:
            raise MemoryRejected("Invalid record ID")
        clause, params = self._filter()
        with self._store._session() as connection:
            row = connection.execute(
                f"SELECT {_COLUMNS} FROM memory_record r WHERE r.id = ? AND {clause}",
                (record_id, *params),
            ).fetchone()
        return _record(row) if row else None

    def _lexical(self, terms: list[str]) -> list[tuple[Record, float]]:
        if not terms:
            return []
        clause, params = self._filter()
        # Terms are word characters only, so quoting them yields a literal phrase per term.
        expression = " OR ".join(f'"{term}"' for term in terms)
        with self._store._session() as connection:
            rows = connection.execute(
                f"SELECT {_COLUMNS}, bm25(memory_lexical) FROM memory_lexical "
                f"JOIN memory_record r ON r.id = memory_lexical.rowid "
                f"WHERE memory_lexical MATCH ? AND {clause} "
                "ORDER BY bm25(memory_lexical), r.id DESC LIMIT ?",
                (expression, *params, CANDIDATES),
            ).fetchall()
        return [(_record(row[:8]), -row[8]) for row in rows]

    def _semantic(self, query: str) -> list[tuple[Record, float]]:
        store = self._store
        # Reuse boxed query values across the scan instead of converting each
        # float from the array once per matching record.
        target = store._embed_query(query).tolist()
        clause, params = self._filter()
        floor = store.similarity_floor
        with store._session() as connection:
            # Score with only IDs and vectors, then read the few records that qualify.
            connection.execute("PRAGMA mmap_size = 67108864")
            rows = connection.execute(
                f"SELECT r.id, v.vector FROM memory_vector v "
                f"JOIN memory_record r ON r.id = v.record_id "
                f"WHERE v.model = ? AND v.dims = ? AND {clause}",
                (store.embedder.model, len(target), *params),
            )
            scores = _scores(rows, target, floor)
            best = sorted(scores, key=lambda key: (-scores[key], -key))[:CANDIDATES]
            records = {}
            if best:
                marks = ", ".join("?" for _ in best)
                for row in connection.execute(
                    f"SELECT {_COLUMNS} FROM memory_record r WHERE r.id IN ({marks}) AND {clause}",
                    (*best, *params),
                ):
                    records[row[0]] = _record(row)
        return [(records[key], scores[key]) for key in best if key in records]

    def search(self, query: str, k: int = 5) -> list[Hit]:
        if type(k) is not int or not 1 <= k <= MAX_RESULTS:
            raise MemoryRejected(f"Request 1 to {MAX_RESULTS} results")
        terms = query_terms(query)
        lexical = self._lexical(terms)
        semantic = []
        if self._store.embedder is not None:
            try:
                semantic = self._semantic(" ".join(query.split()))
            except EmbeddingUnavailable:
                semantic = []
        if not semantic:
            return [Hit(record, score, "lexical") for record, score in lexical[:k]]
        # Reciprocal rank fusion. Scores from the two indexes are not comparable.
        fused: dict[int, list] = {}
        for method, ranked in (("lexical", lexical), ("semantic", semantic)):
            for rank, (record, _) in enumerate(ranked, 1):
                entry = fused.setdefault(record.id, [record, 0.0, set()])
                entry[1] += 1 / (RRF_K + rank)
                entry[2].add(method)
        ordered = sorted(fused.values(), key=lambda item: (-item[1], -item[0].id))
        return [
            Hit(record, score, "hybrid" if len(methods) == 2 else next(iter(methods)))
            for record, score, methods in ordered[:k]
        ]

    def forget(self, record_id: int) -> bool:
        """Delete one record in this view. Triggers remove its derived index entries."""
        if type(record_id) is not int or record_id < 1:
            raise MemoryRejected("Invalid record ID")
        marks = ", ".join("?" for _ in self.scopes)
        with self._store._session() as connection:
            removed = connection.execute(
                f"DELETE FROM memory_record WHERE id = ? AND owner = ? AND scope IN ({marks})",
                (record_id, self._store.owner, *sorted(scope.value for scope in self.scopes)),
            ).rowcount
        if removed:
            log.info("memory_forgotten")
        return bool(removed)

    def forget_all(self) -> int:
        marks = ", ".join("?" for _ in self.scopes)
        with self._store._session() as connection:
            removed = connection.execute(
                f"DELETE FROM memory_record WHERE owner = ? AND scope IN ({marks})",
                (self._store.owner, *sorted(scope.value for scope in self.scopes)),
            ).rowcount
        if removed:
            log.info("memory_forgotten")
        return removed
