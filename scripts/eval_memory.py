"""Retrieval evaluation on synthetic memory. Decides whether a semantic index is warranted.

uv run --locked python -B -m scripts.eval_memory
uv run --locked --extra backend python -B -m scripts.eval_memory --semantic

Facts and queries are synthetic. Queries fall into three groups: shared keywords,
inflected forms and paraphrases with no shared content word. Every query also runs in a
view that excludes the expected scope, which must return nothing from that scope.
Questions with no saved answer measure how often a method returns something anyway.
`--semantic` adds the pinned local embedding model, compares full-text, vector and fused
ranking, and sweeps the similarity floor.
"""

import argparse
import tempfile
from pathlib import Path
from statistics import mean, median
from time import perf_counter

from apps.backend.memory.store import SIMILARITY_FLOOR, MemoryStore, Origin, Scope, query_terms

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


ABSENT = [
    ("what is my favourite football team", P),
    ("which airline do I fly with", P),
    ("what is my dog's name", P),
    ("did the spreadsheet export finish", T),
]
FLOORS = (0.3, 0.35, 0.4, 0.45, 0.5, 0.55, 0.6, 0.65, 0.7)


def _rank(ids: list[int], expected: int) -> tuple[bool, bool, float]:
    rank = ids.index(expected) + 1 if expected in ids[:3] else 0
    return rank == 1, rank > 0, 1 / rank if rank else 0.0


def evaluate(folder: Path, embedder=None, floor: float = SIMILARITY_FLOOR) -> dict:
    # Collect raw similarities with no floor, then apply each floor offline.
    store = MemoryStore(folder / "eval.sqlite3", embedder=embedder, similarity_floor=-1.0)
    started = perf_counter()
    ids = {}
    for key, (scope, text) in FACTS.items():
        origin = Origin.OPERATOR if scope is P else Origin.AGENT_TASK
        ids[key] = store.remember(scope, text, origin=origin).id
    indexing = perf_counter() - started
    methods: dict[str, dict[str, list]] = {}
    similarities = []  # (group, expected similarity, best similarity, best is expected)
    timings = []
    leaks = 0
    for group, query, expected in QUERIES:
        scope = FACTS[expected][0]
        view = store.view(scope)
        # The evaluation reads the two ranked lists separately before fusion.
        lexical = [record.id for record, _ in view._lexical(query_terms(query))]
        methods.setdefault("lexical", {}).setdefault(group, []).append(
            _rank(lexical, ids[expected])
        )
        if embedder is not None:
            begun = perf_counter()
            semantic = view._semantic(query)
            timings.append(perf_counter() - begun)
            ranked = [record.id for record, _ in semantic]
            score = {record.id: value for record, value in semantic}
            similarities.append(
                (group, score.get(ids[expected], -1.0), semantic[0][1], ranked[0] == ids[expected])
            )
            methods.setdefault("semantic", {}).setdefault(group, []).append(
                _rank(ranked, ids[expected])
            )
            store.similarity_floor = floor
            fused = [hit.record.id for hit in view.search(query, 3)]
            store.similarity_floor = -1.0
            methods.setdefault("fused", {}).setdefault(group, []).append(
                _rank(fused, ids[expected])
            )
        other = T if scope is P else P
        leaks += sum(hit.record.scope is scope for hit in store.view(other).search(query, 20))
    absent = []
    for query, scope in ABSENT:
        view = store.view(scope)
        best = view._semantic(query)[0][1] if embedder is not None else None
        absent.append((bool(view._lexical(query_terms(query))), best))
    return {
        "methods": methods,
        "leaks": leaks,
        "similarities": similarities,
        "absent": absent,
        "timings": timings,
        "indexing": indexing,
    }


def _row(name: str, rows: list) -> str:
    return (
        f"{name:<11} {len(rows):>7} {mean(r[0] for r in rows):>9.2f} "
        f"{mean(r[1] for r in rows):>9.2f} {mean(r[2] for r in rows):>6.2f}"
    )


def report(result: dict) -> None:
    for method, groups in result["methods"].items():
        print(f"\n{method}")
        print(f"{'Group':<11} {'Queries':>7} {'Recall@1':>9} {'Recall@3':>9} {'MRR@3':>6}")
        everything = []
        for group, rows in groups.items():
            everything.extend(rows)
            print(_row(group, rows))
        print(_row("all", everything))
    print(f"\nOut-of-scope results: {result['leaks']}")
    lexical_absent = sum(found for found, _ in result["absent"])
    print(f"Unanswerable questions with a full-text result: {lexical_absent} of {len(ABSENT)}")
    if not result["similarities"]:
        print("Semantic index: not evaluated. Pass --semantic with the backend extra.")
        return
    timings = result["timings"]
    print(
        f"Indexing {len(FACTS)} facts: {result['indexing']:.2f} s. Query embedding and ranking: "
        f"median {median(timings) * 1000:.0f} ms, max {max(timings) * 1000:.0f} ms"
    )
    correct = [expected for _, expected, _, top in result["similarities"] if top]
    wrong = [best for _, _, best, top in result["similarities"] if not top]
    absent = [best for _, best in result["absent"]]
    print(
        f"Similarity of correct top results: min {min(correct):.3f}, median {median(correct):.3f}"
    )
    if wrong:
        print(f"Similarity of wrong top results: max {max(wrong):.3f}")
    print(f"Best similarity for unanswerable questions: max {max(absent):.3f}")
    print(f"\n{'Floor':>5} {'Correct kept':>13} {'Wrong kept':>11} {'Unanswerable kept':>18}")
    for floor in FLOORS:
        print(
            f"{floor:>5.2f} {sum(v >= floor for v in correct):>8} of {len(correct):<2} "
            f"{sum(v >= floor for v in wrong):>6} of {len(wrong):<2} "
            f"{sum(v >= floor for v in absent):>13} of {len(absent)}"
        )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--semantic", action="store_true", help="Use the local embedding model")
    options = parser.parse_args()
    embedder = None
    if options.semantic:
        from apps.backend.memory.embedding import OllamaEmbedder

        embedder = OllamaEmbedder()
    with tempfile.TemporaryDirectory(prefix="jarvis-memory-eval-") as folder:
        result = evaluate(Path(folder), embedder)
    if embedder is not None and len(result["similarities"]) != len(QUERIES):
        raise SystemExit("The embedding model was unavailable.")
    report(result)
    return 0 if result["leaks"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
