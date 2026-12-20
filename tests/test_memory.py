"""Offline memory tests. Temporary files only, no model service or developer data."""

import logging
import math
import sqlite3
import sys
import zlib
from array import array
from contextlib import closing

import pytest

from apps.backend.agent.task import Goal, Outcome, Result, history_text
from apps.backend.core.logging import EventFormatter
from apps.backend.memory import store as memory
from apps.backend.memory.__main__ import run
from apps.backend.memory.store import (
    EmbeddingUnavailable,
    MemoryRejected,
    MemoryStore,
    MemoryUnavailable,
    Origin,
    Scope,
)
from apps.backend.version import VERSION

DAY = 86_400


def test_batched_vector_scan_matches_scalar_at_cutoff_and_in_tail(monkeypatch):
    vectors = [
        array("f", values) for values in [(0.6, 0.8), (1, 0), (-1, 0), (0, 1), (0.8, 0.6)] * 207
    ]
    target = [1.0, 0.0]

    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE samples (vector BLOB)")
        db.executemany("INSERT INTO samples VALUES (?)", [(v.tobytes(),) for v in vectors])

        def scan(floor):
            return memory._scores(db.execute("SELECT rowid, vector FROM samples"), target, floor)

        cutoff = vectors[0][0]
        thresholds = [cutoff, math.nextafter(cutoff, 1.0), -1.0]
        expected = [
            {i: v[0] for i, v in enumerate(vectors, 1) if v[0] >= floor} for floor in thresholds
        ]
        assert [scan(floor) for floor in thresholds] == expected
        monkeypatch.setitem(sys.modules, "numpy", None)
        assert [scan(floor) for floor in thresholds] == expected


AXES = {
    "coffee": 0, "espresso": 0, "latte": 0,
    "dark": 1, "night": 1, "theme": 1,
    "metric": 2, "celsius": 2, "kilometres": 2, "units": 2,
    "morning": 3, "early": 3, "dawn": 3,
}  # fmt: skip


class Clock:
    def __init__(self):
        self.now = 1_800_000_000.0

    def __call__(self):
        return self.now


class Concepts:
    """Deterministic test embedder: words map to shared concept axes."""

    model = "test-concepts"

    def __init__(self):
        self.calls = 0
        self.fail = False

    def embed(self, texts):
        self.calls += 1
        if self.fail:
            raise EmbeddingUnavailable
        vectors = []
        for text in texts:
            vector = [0.0] * 64
            for word in text.lower().replace(".", " ").split():
                vector[AXES.get(word, 4 + zlib.crc32(word.encode()) % 60)] += 1.0
            vectors.append(vector)
        return vectors


def open_store(tmp_path, **options):
    options.setdefault("clock", Clock())
    return MemoryStore(tmp_path / "memory.sqlite3", **options)


def prefer(store, text, **options):
    return store.remember(Scope.PREFERENCE, text, origin=Origin.OPERATOR, **options)


def history(store, text, **options):
    return store.remember(Scope.TASK_HISTORY, text, origin=Origin.AGENT_TASK, **options)


def test_approved_facts_survive_restart_with_provenance(tmp_path):
    clock = Clock()
    first = open_store(tmp_path, clock=clock)
    saved = prefer(first, "I prefer  metric units\tfor weather")
    assert saved.text == "I prefer metric units for weather" and "metric" not in repr(saved)
    del first

    restarted = open_store(tmp_path, clock=clock)
    (hit,) = restarted.view(Scope.PREFERENCE).search("which units do I prefer?")
    record = hit.record
    assert hit.method == "lexical" and record.id == saved.id
    assert (record.owner, record.scope, record.origin) == (
        "operator",
        Scope.PREFERENCE,
        Origin.OPERATOR,
    )
    assert record.created == int(clock.now) and record.expires is None
    assert record.app_version == VERSION
    # Porter stemming matches inflected forms.
    assert restarted.view(Scope.PREFERENCE).search("preferences")[0].record.id == saved.id


def test_reads_and_deletes_are_scoped_before_ranking(tmp_path):
    store = open_store(tmp_path)
    preference = prefer(store, "Use a dark theme in the evening")
    task = history(store, "Practice note task completed with dark theme check")
    preferences = store.view(Scope.PREFERENCE)
    tasks = store.view(Scope.TASK_HISTORY)

    assert [hit.record.id for hit in preferences.search("dark theme", 20)] == [preference.id]
    assert [record.id for record in tasks.list()] == [task.id]
    assert preferences.get(task.id) is None and tasks.get(task.id).id == task.id
    assert preferences.forget(task.id) is False and tasks.get(task.id) is not None
    both = store.view(Scope.PREFERENCE, "task_history")
    assert {hit.record.id for hit in both.search("dark")} == {preference.id, task.id}

    other = open_store(tmp_path, owner="guest")
    assert other.view(*Scope).search("dark") == [] and other.view(*Scope).list() == []
    assert other.view(*Scope).forget(preference.id) is False
    assert other.view(*Scope).forget_all() == 0
    assert store.view(*Scope).get(preference.id) is not None


def test_forget_removes_derived_entries_and_raw_content(tmp_path):
    concepts = Concepts()
    store = open_store(tmp_path, embedder=concepts)
    keep = prefer(store, "Morning briefings should be short")
    gone = prefer(store, "Espresso order zanzibarquokka at dawn")
    assert store.derived(gone.id) == (1, 1)

    assert store.view(Scope.PREFERENCE).forget(gone.id) is True
    assert store.derived(gone.id) == (0, 0) and store.orphans() == 0
    assert store.view(Scope.PREFERENCE).search("zanzibarquokka") == []
    assert store.derived(keep.id) == (1, 1)
    assert b"zanzibarquokka" not in (tmp_path / "memory.sqlite3").read_bytes()

    history(store, "Practice note task cancelled with 0 of 2 steps verified")
    assert store.view(Scope.TASK_HISTORY).forget_all() == 1
    assert store.view(*Scope).list() == [keep]
    assert store.orphans() == 0


def test_retention_hides_then_purges_with_derived_entries(tmp_path):
    clock = Clock()
    store = open_store(tmp_path, clock=clock, embedder=Concepts())
    task = history(store, "Practice note task completed")
    brief = prefer(store, "Keep summaries brief", retention_days=1)
    assert task.expires == task.created + 90 * DAY and brief.expires == brief.created + DAY

    clock.now += DAY
    assert store.view(*Scope).search("brief") == []
    assert [record.id for record in store.view(*Scope).list()] == [task.id]
    assert store.derived(brief.id) == (1, 1)
    assert store.purge_expired() == 1 and store.derived(brief.id) == (0, 0)

    clock.now += 90 * DAY
    open_store(tmp_path, clock=clock)  # Opening purges expired records.
    assert store.derived(task.id) == (0, 0) and store.orphans() == 0


@pytest.mark.parametrize(
    "text",
    [
        "",
        "   ",
        "x" * 501,
        "line\x07bell",
        "my password: hunter2",
        "API key = abc",
        "the pin is: 4821",
        "card 4111 1111 1111 1111",
        "sk-abcdefghijklmnopqrstuvwx",
        "AKIAABCDEFGHIJKLMNOP",
        "ghp_abcdefghijklmnopqrstuvwx123",
        "-----BEGIN PRIVATE KEY-----",
        "token eyJhbGciOiJIUzI1NiJ9.payload",
        "a" * 40,
        None,
    ],
)
def test_rejects_invalid_and_credential_like_text(tmp_path, text):
    store = open_store(tmp_path)
    with pytest.raises(MemoryRejected) as error:
        prefer(store, text)
    if isinstance(text, str) and text.strip():
        assert text.strip() not in str(error.value)
    assert store.view(*Scope).list() == []


def test_rejects_wrong_provenance_scope_and_limits(tmp_path, monkeypatch):
    store = open_store(tmp_path)
    with pytest.raises(MemoryRejected):
        store.remember(Scope.PREFERENCE, "Model says remember this", origin=Origin.AGENT_TASK)
    with pytest.raises(MemoryRejected):
        store.remember(Scope.TASK_HISTORY, "Operator wrote history", origin=Origin.OPERATOR)
    with pytest.raises(MemoryRejected):
        store.remember("secrets", "Unknown scope", origin=Origin.OPERATOR)
    with pytest.raises(MemoryRejected):
        store.remember(Scope.PREFERENCE, "Unknown origin", origin="model")
    for days in (0, 3651, True, 1.5):
        with pytest.raises(MemoryRejected):
            prefer(store, "Bad retention", retention_days=days)
    with pytest.raises(MemoryRejected):
        store.view()
    with pytest.raises(MemoryRejected):
        store.view("everything")
    view = store.view(*Scope)
    for query in ("", "x" * 201, "tab\tquery"):
        with pytest.raises(MemoryRejected):
            view.search(query)
    for k in (0, 21, True):
        with pytest.raises(MemoryRejected):
            view.search("valid", k)
    for bad in (0, -1, "1", True):
        with pytest.raises(MemoryRejected):
            view.forget(bad)
    with pytest.raises(MemoryRejected):
        view.list(0)
    for owner in ("", "Operator", "a/b", "x" * 65):
        with pytest.raises(MemoryRejected):
            open_store(tmp_path, owner=owner)

    monkeypatch.setattr(memory, "MAX_RECORDS", 2)
    prefer(store, "First")
    prefer(store, "Second")
    with pytest.raises(MemoryRejected):
        prefer(store, "Third")


def test_query_syntax_is_literal(tmp_path):
    store = open_store(tmp_path)
    saved = prefer(store, "Prefer NEAR term quotes and stars")
    view = store.view(Scope.PREFERENCE)
    for query in ('"unbalanced', "NEAR(a b)", "star*", "text:quotes", "a OR AND NOT", "^-:()"):
        view.search(query)
    assert view.search("?!") == [] and view.search("what is my") == []
    assert [hit.record.id for hit in view.search('"quotes" AND')] == [saved.id]


def test_records_are_immutable_and_schema_is_checked(tmp_path):
    store = open_store(tmp_path)
    saved = prefer(store, "Original text")
    path = tmp_path / "memory.sqlite3"
    with (
        closing(sqlite3.connect(path)) as connection,
        connection,
        pytest.raises(sqlite3.IntegrityError),
    ):
        connection.execute("UPDATE memory_record SET text = 'changed' WHERE id = ?", (saved.id,))
    with (
        closing(sqlite3.connect(path)) as connection,
        connection,
        pytest.raises(sqlite3.IntegrityError),
    ):
        connection.execute(
            "INSERT INTO memory_record VALUES (NULL, 'operator', 'preference', "
            "'operator_entry', 0, 'unapproved', 1, NULL, '0.1.0')"
        )
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute("UPDATE memory_meta SET schema_version = 99")
    with pytest.raises(MemoryUnavailable):
        open_store(tmp_path)

    (tmp_path / "folder.sqlite3").mkdir()
    with pytest.raises(MemoryUnavailable):
        MemoryStore(tmp_path / "folder.sqlite3")


def test_semantic_retrieval_fuses_with_lexical_and_falls_back(tmp_path):
    concepts = Concepts()
    store = open_store(tmp_path, embedder=concepts)
    coffee = prefer(store, "Latte without sugar")
    theme = prefer(store, "Night theme after sunset")
    prefer(store, "Celsius and kilometres")
    view = store.view(Scope.PREFERENCE)

    (top, *_) = view.search("espresso")  # No shared word with the stored text.
    assert top.record.id == coffee.id and top.method == "semantic"
    (top, *_) = view.search("dark theme")
    assert top.record.id == theme.id and top.method == "hybrid"

    concepts.fail = True
    assert [hit.method for hit in view.search("theme")] == ["lexical"]
    offline = prefer(store, "Early dawn alarms")
    assert store.derived(offline.id) == (1, 0)
    concepts.fail = False
    assert store.index_missing() == 1 and store.derived(offline.id) == (1, 1)
    assert view.search("morning")[0].record.id == offline.id

    # Vectors from another model are ignored rather than compared.
    other = Concepts()
    other.model = "other-model"
    switched = open_store(tmp_path, embedder=other)
    assert switched.view(Scope.PREFERENCE).search("espresso") == []
    assert switched.index_missing() == 4
    assert switched.view(Scope.PREFERENCE).search("espresso")[0].record.id == coffee.id


@pytest.mark.parametrize(
    "vectors",
    [
        [[math.nan, 1.0]],
        [[0.0, 0.0]],
        [["a", 1.0]],
        [[1.0] * (memory.MAX_DIMS + 1)],
        [],
        "not a list",
    ],
)
def test_untrusted_embedder_output_is_not_indexed(tmp_path, vectors):
    class Broken:
        model = "broken"

        def embed(self, texts):
            return vectors

    store = open_store(tmp_path, embedder=Broken())
    saved = prefer(store, "Still stored lexically")
    assert store.derived(saved.id) == (1, 0)
    assert [hit.method for hit in store.view(Scope.PREFERENCE).search("stored")] == ["lexical"]


def test_vectors_with_mismatched_dimensions_are_rejected(tmp_path):
    class Ragged:
        model = "ragged"

        def embed(self, texts):
            return [[1.0, 0.0], [1.0, 0.0, 0.0]][: len(texts)]

    store = open_store(tmp_path)
    prefer(store, "One")
    prefer(store, "Two")
    ragged = open_store(tmp_path, embedder=Ragged())
    with pytest.raises(EmbeddingUnavailable):
        ragged.index_missing()


def test_events_carry_no_content(tmp_path, caplog):
    store = open_store(tmp_path)
    with caplog.at_level(logging.INFO, logger="jarvis"):
        saved = prefer(store, "Private preference text")
        store.view(Scope.PREFERENCE).search("private")
        store.view(Scope.PREFERENCE).forget(saved.id)
    events = [EventFormatter().format(record) for record in caplog.records]
    assert [record.msg for record in caplog.records] == ["memory_recorded", "memory_forgotten"]
    assert all("Private" not in event and "private" not in event for event in events)


def test_task_history_excludes_the_operator_note():
    goal = Goal("Secret practice words", toggle=True, inspect_scroll=False)
    text = history_text(goal, Result(Outcome.INTERRUPTED, 1))
    assert text == (
        "Practice note task interrupted with 1 of 3 steps verified: "
        "Launch practice pad, Type into practice editor, Click checkbox"
    )
    assert "Secret" not in text


def test_cli_remembers_searches_lists_and_forgets(tmp_path, capsys):
    database = ["--database", str(tmp_path / "cli.sqlite3"), "--no-semantic"]
    assert run([*database, "remember", "Answer in British English", "--days", "30"]) == 0
    assert "Remembered #1" in capsys.readouterr().out
    assert run([*database, "search", "english", "--scope", "preference"]) == 0
    output = capsys.readouterr().out
    assert "#1 [preference] Answer in British English" in output and "lexical" in output
    assert run([*database, "search", "english", "--scope", "task_history"]) == 0
    assert "No matching records." in capsys.readouterr().out
    assert run([*database, "list"]) == 0
    assert "from operator_entry" in capsys.readouterr().out

    assert run([*database, "remember", "password: hunter2"]) == 2
    error = capsys.readouterr().err
    assert "credential" in error and "hunter2" not in error

    assert run([*database, "forget", "1"]) == 0
    assert run([*database, "forget", "1"]) == 1
    assert run([*database, "forget", "--all", "task_history"]) == 0
    assert run([*database, "purge"]) == 0
    capsys.readouterr()
    assert run([*database, "list"]) == 0
    assert "No saved records." in capsys.readouterr().out
    with pytest.raises(SystemExit):
        run([*database, "list", "--scope", "secrets"])


def test_cli_semantic_search_backfills_and_index_command(tmp_path, capsys, monkeypatch):
    from apps.backend.memory import __main__ as cli

    database = ["--database", str(tmp_path / "cli.sqlite3")]
    assert run([*database, "--no-semantic", "remember", "Latte without sugar"]) == 0
    assert run([*database, "--no-semantic", "index"]) == 1
    concepts = Concepts()
    monkeypatch.setattr(cli, "embedder", lambda disabled: None if disabled else concepts)
    capsys.readouterr()
    # Saved without a vector, then indexed by the next semantic search.
    assert run([*database, "search", "espresso"]) == 0
    output = capsys.readouterr().out
    assert "Latte without sugar" in output and output.rstrip().endswith("| semantic")
    assert run([*database, "remember", "Night theme"]) == 0
    assert run([*database, "index"]) == 0
    assert "Indexed 0 records." in capsys.readouterr().out
    concepts.fail = True
    assert run([*database, "--no-semantic", "remember", "Dawn alarms"]) == 0
    assert run([*database, "index"]) == 1
    assert run([*database, "search", "theme"]) == 0
    output = capsys.readouterr().out
    assert "Night theme" in output and output.rstrip().endswith("| lexical")


class Wide(Concepts):
    """Concept vectors padded to 1024 values, as the real model returns."""

    def embed(self, texts):
        return [vector + [0.01] * (1024 - len(vector)) for vector in super().embed(texts)]


def test_long_vectors_are_shortened_to_the_stored_width(tmp_path):
    store = open_store(tmp_path, embedder=Wide())
    record = prefer(store, "Use metric units")
    with closing(sqlite3.connect(store.path)) as db:
        (dims, blob) = db.execute(
            "SELECT dims, vector FROM memory_vector WHERE record_id = ?", (record.id,)
        ).fetchone()
    assert dims == memory.VECTOR_DIMS and len(blob) == 4 * memory.VECTOR_DIMS
    hits = store.view(Scope.PREFERENCE).search("celsius kilometres")
    assert [hit.record.id for hit in hits] == [record.id]


def test_vectors_stored_before_phase_14_are_shortened_in_place(tmp_path):
    store = open_store(tmp_path, embedder=Wide())
    kept = prefer(store, "Use metric units")
    dropped = prefer(store, "Dark theme at night")
    with closing(sqlite3.connect(store.path)) as db, db:
        wide = [1.0 / math.sqrt(1024)] * 1024
        db.execute(
            "UPDATE memory_vector SET dims = 1024, vector = ? WHERE record_id = ?",
            (memory.array("f", wide).tobytes(), kept.id),
        )
        # Leading values all zero: nothing usable remains after shortening.
        db.execute(
            "UPDATE memory_vector SET dims = 1024, vector = ? WHERE record_id = ?",
            (memory.array("f", [0.0] * 512 + [1.0] * 512).tobytes(), dropped.id),
        )
    open_store(tmp_path, embedder=Wide())
    with closing(sqlite3.connect(store.path)) as db:
        rows = dict(db.execute("SELECT record_id, dims FROM memory_vector").fetchall())
        (blob,) = db.execute(
            "SELECT vector FROM memory_vector WHERE record_id = ?", (kept.id,)
        ).fetchone()
    assert rows == {kept.id: memory.VECTOR_DIMS}
    vector = memory.array("f")
    vector.frombytes(blob)
    assert math.isclose(math.sumprod(vector, vector), 1.0, rel_tol=1e-5)
    # The record without a vector is still found by text.
    assert store.view(Scope.PREFERENCE).search("dark theme")[0].record.id == dropped.id
