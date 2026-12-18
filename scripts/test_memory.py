"""Phase 11 acceptance on a disposable store. Each stage runs in a fresh interpreter.

uv run --locked python -B -m scripts.test_memory

Stage one saves approved preferences and task history, then exits. Stage two is a restart:
it retrieves the facts, checks scope and owner isolation, forgets records and verifies that
their lexical and vector entries are gone and the raw file no longer contains them. The
vector index uses a fixture embedder by default. `--live` uses the pinned local model and
needs the backend extra and a running Ollama.

uv run --locked --extra backend python -B -m scripts.test_memory --live
"""

import argparse
import json
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

from apps.backend.memory.store import MemoryStore, Origin, Scope

MARKER = "quokkablue"
FIXTURE_AXES = {"tea": 0, "chai": 0, "green": 0, "quiet": 1, "silent": 1, "mute": 1}


class FixtureEmbedder:
    model = "fixture-concepts"

    def embed(self, texts):
        vectors = []
        for text in texts:
            vector = [0.0] * 32
            for word in text.lower().split():
                vector[FIXTURE_AXES.get(word, 2 + zlib.crc32(word.encode()) % 30)] += 1.0
            vectors.append(vector)
        return vectors


LIVE = False
SEMANTIC_QUERY = {False: "chai", True: "which beverage do I enjoy"}


def open_store(path: Path, owner: str = "operator") -> MemoryStore:
    if LIVE:
        from apps.backend.memory.embedding import OllamaEmbedder

        return MemoryStore(path, owner=owner, embedder=OllamaEmbedder())
    return MemoryStore(path, owner=owner, embedder=FixtureEmbedder())


def write(path: Path) -> dict:
    store = open_store(path)
    tea = store.remember(Scope.PREFERENCE, "I drink green tea", origin=Origin.OPERATOR)
    secret = store.remember(
        Scope.PREFERENCE, f"Nickname {MARKER} for reminders", origin=Origin.OPERATOR
    )
    task = store.remember(
        Scope.TASK_HISTORY,
        "Practice note task completed with 3 of 3 steps verified",
        origin=Origin.AGENT_TASK,
    )
    guest = open_store(path, owner="guest").remember(
        Scope.PREFERENCE, "Guest likes quiet mornings", origin=Origin.OPERATOR
    )
    return {"tea": tea.id, "marker": secret.id, "task": task.id, "guest": guest.id}


def verify(path: Path, ids: dict) -> dict:
    store = open_store(path)
    preferences = store.view(Scope.PREFERENCE)
    tasks = store.view(Scope.TASK_HISTORY)
    checks = {}
    checks["lexical retrieval after restart"] = [
        hit.record.id for hit in preferences.search("what tea do I drink")
    ][:1] == [ids["tea"]]
    semantic = preferences.search(SEMANTIC_QUERY[LIVE])
    checks["semantic retrieval after restart"] = bool(semantic) and (
        semantic[0].record.id == ids["tea"] and semantic[0].method in ("semantic", "hybrid")
    )
    checks["provenance kept"] = (
        preferences.get(ids["tea"]).origin is Origin.OPERATOR
        and tasks.get(ids["task"]).origin is Origin.AGENT_TASK
    )
    checks["preference view excludes task history"] = (
        preferences.get(ids["task"]) is None
        and all(hit.record.scope is Scope.PREFERENCE for hit in preferences.search("task note"))
        and preferences.forget(ids["task"]) is False
    )
    checks["task view excludes preferences"] = tasks.search("green tea") == []
    checks["other owner excluded"] = (
        store.view(*Scope).get(ids["guest"]) is None
        and store.view(*Scope).search("quiet mornings") == []
        and store.view(*Scope).forget(ids["guest"]) is False
    )
    checks["derived entries present before forget"] = store.derived(ids["marker"]) == (1, 1)
    checks["forget returns true"] = preferences.forget(ids["marker"])
    checks["derived entries removed with source"] = store.derived(ids["marker"]) == (0, 0)
    checks["forgotten text not retrievable"] = preferences.search(MARKER) == []
    checks["forgotten text absent from file"] = MARKER.encode() not in path.read_bytes()
    checks["task history forgotten by scope"] = tasks.forget_all() == 1
    checks["no orphaned index entries"] = store.orphans() == 0
    checks["guest record untouched"] = (
        open_store(path, owner="guest").view(Scope.PREFERENCE).get(ids["guest"]) is not None
    )
    return checks


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--stage", choices=("write", "verify"))
    parser.add_argument("--database", type=Path)
    parser.add_argument("--ids")
    parser.add_argument("--live", action="store_true", help="Use the pinned embedding model")
    options = parser.parse_args()
    global LIVE
    LIVE = options.live
    if options.stage == "write":
        print(json.dumps(write(options.database)))
        return 0
    if options.stage == "verify":
        print(json.dumps(verify(options.database, json.loads(options.ids))))
        return 0

    with tempfile.TemporaryDirectory(prefix="jarvis-memory-") as folder:
        database = Path(folder) / "memory.sqlite3"
        command = [sys.executable, "-B", "-m", "scripts.test_memory", "--database", str(database)]
        if LIVE:
            command.append("--live")
        first = subprocess.run(
            [*command, "--stage", "write"], capture_output=True, text=True, check=True
        )
        ids = first.stdout.strip()
        second = subprocess.run(
            [*command, "--stage", "verify", "--ids", ids],
            capture_output=True,
            text=True,
            check=True,
        )
        checks = json.loads(second.stdout)
    for name, passed in checks.items():
        print(f"{'PASS' if passed else 'FAIL'}  {name}")
    print(f"{sum(checks.values())} of {len(checks)} checks passed across a process restart")
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
