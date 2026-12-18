"""Retrieval evaluation on synthetic memory. Decides whether a semantic index is warranted.

uv run --locked python -B -m scripts.eval_memory

Facts and queries are synthetic. Queries fall into three groups: shared keywords,
inflected forms and paraphrases with no shared content word. Every query also runs in a
view that excludes the expected scope, which must return nothing from that scope.
Only the lexical index is evaluated, because no live embedding model is approved.
"""

import argparse
import tempfile
from pathlib import Path
from statistics import mean

from apps.backend.memory.store import MemoryStore, Origin, Scope

P, T = Scope.PREFERENCE, Scope.TASK_HISTORY
FACTS = {
    "units": (P, "Use metric units for weather and distances"),
    "english": (P, "Write replies in British English spelling"),
    "brief": (P, "Keep answers short unless I ask for detail"),
    "theme": (P, "Switch to a dark theme in the evening"),
    "coffee": (P, "I drink coffee without sugar"),
    "meetings": (P, "Avoid scheduling meetings before ten in the morning"),
    "editor": (P, "My preferred code editor is Visual Studio Code"),
    "python": (P, "Format Python with Ruff before committing"),
    "music": (P, "Play instrumental music while I focus"),
    "voice": (P, "Speak responses at a slower speaking rate"),
    "files": (P, "Save downloaded reports in the Finance folder"),
    "calls": (P, "Mute notifications during video calls"),
    "toggle": (T, "Practice note task completed with 3 of 3 steps verified"),
    "scroll": (T, "Practice note task interrupted with 1 of 5 steps verified"),
    "expired": (T, "Practice note task expired with 0 of 2 steps verified"),
    "cancel": (T, "Practice note task cancelled with 2 of 3 steps verified"),
}
QUERIES = [
    ("keyword", "metric units", "units"),
    ("keyword", "British English", "english"),
    ("keyword", "dark theme", "theme"),
    ("keyword", "coffee sugar", "coffee"),
    ("keyword", "code editor", "editor"),
    ("keyword", "Ruff formatting Python", "python"),
    ("keyword", "instrumental music", "music"),
    ("keyword", "Finance folder", "files"),
    ("keyword", "interrupted practice task", "scroll"),
    ("keyword", "cancelled task", "cancel"),
    ("inflected", "scheduled meeting", "meetings"),
    ("inflected", "muting notification", "calls"),
    ("inflected", "speaking slowly", "voice"),
    ("inflected", "editors I prefer", "editor"),
    ("inflected", "expiring tasks", "expired"),
    ("inflected", "completing a task", "toggle"),
    ("paraphrase", "what temperature scale should you use", "units"),
    ("paraphrase", "how long should responses be", "brief"),
    ("paraphrase", "night mode", "theme"),
    ("paraphrase", "how do I take my espresso", "coffee"),
    ("paraphrase", "when can I book appointments", "meetings"),
    ("paraphrase", "which IDE do I use", "editor"),
    ("paraphrase", "background songs while concentrating", "music"),
    ("paraphrase", "where do PDFs I fetch go", "files"),
    ("paraphrase", "silence alerts on Zoom", "calls"),
    ("paraphrase", "talk more slowly", "voice"),
    ("paraphrase", "which American or UK dialect", "english"),
    ("paraphrase", "lint tool for my scripts", "python"),
]


def evaluate(folder: Path) -> dict:
    store = MemoryStore(folder / "eval.sqlite3")
    ids = {}
    for key, (scope, text) in FACTS.items():
        origin = Origin.OPERATOR if scope is P else Origin.AGENT_TASK
        ids[key] = store.remember(scope, text, origin=origin).id
    groups: dict[str, list[tuple[bool, bool, float]]] = {}
    leaks = 0
    for group, query, expected in QUERIES:
        scope = FACTS[expected][0]
        ranked = [hit.record.id for hit in store.view(scope).search(query, 3)]
        rank = ranked.index(ids[expected]) + 1 if ids[expected] in ranked else 0
        groups.setdefault(group, []).append((rank == 1, rank > 0, 1 / rank if rank else 0.0))
        other = T if scope is P else P
        leaks += sum(hit.record.scope is scope for hit in store.view(other).search(query, 20))
    return {"groups": groups, "leaks": leaks}


def main() -> int:
    argparse.ArgumentParser(description=__doc__).parse_args()
    with tempfile.TemporaryDirectory(prefix="jarvis-memory-eval-") as folder:
        result = evaluate(Path(folder))
    print(f"{'Group':<11} {'Queries':>7} {'Recall@1':>9} {'Recall@3':>9} {'MRR@3':>6}")
    everything = []
    for group, rows in result["groups"].items():
        everything.extend(rows)
        print(
            f"{group:<11} {len(rows):>7} {mean(r[0] for r in rows):>9.2f} "
            f"{mean(r[1] for r in rows):>9.2f} {mean(r[2] for r in rows):>6.2f}"
        )
    print(
        f"{'all':<11} {len(everything):>7} {mean(r[0] for r in everything):>9.2f} "
        f"{mean(r[1] for r in everything):>9.2f} {mean(r[2] for r in everything):>6.2f}"
    )
    print(f"Out-of-scope results: {result['leaks']}")
    print("Semantic index: not evaluated. No approved embedding model is available.")
    return 0 if result["leaks"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
