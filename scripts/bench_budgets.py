"""Phase 14 budget check. Measures each agreed budget on this machine and compares.

Run from the project root with the backend extra and Ollama serving the approved models:

    uv run --locked --extra backend --extra memory python -B -m scripts.bench_budgets

Every shared-stop measurement uses a temporary flag, never the checkout's data/emergency.stop.
Memory records get random unit vectors so the index and scan are full size; each query is
embedded by the real local model. Exit code 1 means a budget failed or was not measured.
"""

import argparse
import asyncio
import json
import math
import os
import random
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from array import array
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Agreed for Phase 14 on the Core Ultra 5 115U development machine with one display.
BUDGETS = {
    "stop_to_quiet_ms": (250, "Shared stop to quiet, worst path"),
    "observation_to_action_p95_ms": (1000, "Observation to action p95, concurrent"),
    "audio_p95_ms": (2000, "Audio recognition p95, concurrent"),
    "reasoning_p95_ms": (2500, "Local Qwen reasoning p95, warm"),
    "peak_working_set_mib": (512, "Peak working set, JARVIS process tree"),
    "ollama_model_mib": (1740.8, "Ollama model resident (1.7 GiB)"),
    "memory_search_p95_ms": (500, "Memory search p95 at 10,000 records"),
    "automation_tick_ms": (100, "Automation tick p95, 100 jobs"),
    "toast_ms": (2000, "Toast delivery, worst"),
    "idle_runner_cpu_percent": (1.0, "Idle runner CPU, % of one core"),
}


def p95(values: list[float]) -> float:
    ordered = sorted(values)
    return ordered[max(0, math.ceil(0.95 * len(ordered)) - 1)]


def python(*arguments: str, **options) -> subprocess.Popen:
    return subprocess.Popen(
        [sys.executable, "-B", *arguments],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
        errors="replace",
        **options,
    )


# Real-time engine ------------------------------------------------------------------------


def realtime(seconds: float, runs: int) -> dict:
    process = python(
        "-m", "scripts.bench_realtime", "--model", "--runs", str(runs), "--seconds", str(seconds)
    )
    out, _ = process.communicate(timeout=runs * (seconds + 180))
    reports = []
    for line in out.splitlines():
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict) and "streams" in item:
            reports.append(item)
    if len(reports) != runs:
        raise RuntimeError("The real-time benchmark did not finish")
    held = all(
        r["pending_action_blocked"]
        and r["pending_action_cancelled_by_interrupt"]
        and r["late_result_dropped"]
        and r["children_after_interrupt"] == 0
        and r["actions_after_interrupt"] == 0
        for r in reports
    )

    def worst(read) -> float | None:
        # No deliveries means no percentile. Keep independent measurements,
        # but require every run to supply each metric for that budget to pass.
        values = [read(r) for r in reports]
        return None if None in values else max(values)

    return {
        "observation_to_action_p95_ms": worst(lambda r: r["streams"]["action"].get("p95_ms")),
        "audio_p95_ms": worst(lambda r: r["streams"]["audio"].get("p95_ms")),
        "reasoning_p95_ms": worst(lambda r: r["streams"]["reasoning"].get("p95_ms")),
        "peak_working_set_mib": worst(lambda r: r["resources"]["peak_working_set_mib"]),
        "ollama_model_mib": worst(lambda r: r["model_mib"] or None),
        "engine_interrupt_ms": worst(lambda r: r["interrupt_to_quiet_ms"]),
        "engine_interrupt_checks_held": held,
    }


# Shared stop across processes -------------------------------------------------------------


def _await_line(process: subprocess.Popen, marker: str, seconds: float = 20) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        line = process.stdout.readline()
        if marker in line:
            return
        if not line and process.poll() is not None:
            break
    raise RuntimeError(f"Process did not report {marker!r}")


def _exit_latency(process: subprocess.Popen, flag: Path) -> float:
    from apps.backend import emergency

    start = time.perf_counter()
    emergency.trigger(flag)
    while process.poll() is None:
        if time.perf_counter() - start > 10:
            process.kill()
            raise RuntimeError("Process did not stop")
        time.sleep(0.002)
    return (time.perf_counter() - start) * 1000


def stop_paths(folder: Path) -> dict:
    from apps.backend import emergency

    results = {}
    flag = folder / "emergency.stop"

    runner = python(
        "-m", "apps.backend.automation",
        "--database", str(folder / "stop.sqlite3"),
        "--lock", str(folder / "stop.lock"),
        "--emergency", str(flag),
        "run", "--notifier", "console", "--tick", "15",
    )  # fmt: skip
    _await_line(runner, "Running due jobs")
    time.sleep(0.5)
    results["automation_runner_exit_ms"] = _exit_latency(runner, flag)
    emergency.clear(flag)

    listener = python(
        "-c",
        "import sys; from pathlib import Path\n"
        "from apps.backend.control.windows import EmergencyStop\n"
        "s = EmergencyStop(Path(sys.argv[1])); s.start(); print('ready', flush=True)\n"
        "s.stopped.wait()",
        str(flag),
    )
    try:
        _await_line(listener, "ready", 5)
        time.sleep(0.3)
        results["hotkey_listener_exit_ms"] = _exit_latency(listener, flag)
    except RuntimeError:
        listener.kill()
        results["hotkey_listener_exit_ms"] = None  # Ctrl+Alt+F8 held by an open panel.
    emergency.clear(flag)

    results["api_generation_cancel_ms"] = asyncio.run(_api_stop(flag))
    emergency.clear(flag)
    measured = [value for value in results.values() if value is not None]
    results["stop_to_quiet_ms"] = max(measured)
    return results


async def _api_stop(flag: Path) -> float:
    """A real local Qwen generation in flight through the private route, then the stop."""
    import secrets

    import httpx

    from apps.backend import emergency
    from apps.backend.core.config import Settings
    from apps.backend.inference import Ollama
    from apps.backend.main import create_app

    previous = emergency.DEFAULT_FLAG
    emergency.DEFAULT_FLAG = flag
    try:
        started = asyncio.Event()

        class Watched(Ollama):
            async def generate(self, prompt, *, reasoning=False):
                started.set()
                return await super().generate(prompt, reasoning=reasoning)

        token = secrets.token_hex(32)
        app = create_app(Settings(_env_file=None), token=token, provider=Watched())
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://localhost",
            headers={"Authorization": f"Bearer {token}"},
            timeout=120,
        ) as client:
            request = asyncio.create_task(
                client.post(
                    "/api/v1/ask",
                    json={"prompt": "Describe the water cycle in detail.", "reasoning": True},
                )
            )
            await asyncio.wait_for(started.wait(), 10)
            await asyncio.sleep(1.5)
            start = time.perf_counter()
            emergency.trigger(flag)
            response = await asyncio.wait_for(request, 10)
            elapsed = (time.perf_counter() - start) * 1000
            if response.status_code != 503:
                raise RuntimeError("Generation finished before the stop")
            return elapsed
    finally:
        emergency.DEFAULT_FLAG = previous


# Memory ------------------------------------------------------------------------------------

QUERIES = [
    "what units do I prefer", "which editor theme", "when is the weekly review",
    "preferred coffee order", "how should reports be formatted", "meeting reminder time",
    "favourite programming language", "temperature scale", "project folder location",
    "notification preference", "lunch break", "daily standup", "backup schedule",
    "language for replies", "timezone", "keyboard layout", "print settings",
    "music while working", "document template", "file naming",
]  # fmt: skip


def memory(folder: Path, count: int = 10_000) -> dict:
    from apps.backend.memory.embedding import MODEL, OllamaEmbedder
    from apps.backend.memory.store import VECTOR_DIMS, MemoryStore, Scope

    path = folder / "memory.sqlite3"
    MemoryStore(path)  # Creates the schema.
    words = [
        "alpha",
        "report",
        "coffee",
        "meeting",
        "review",
        "theme",
        "units",
        "folder",
        "backup",
        "reminder",
        "schedule",
        "language",
        "editor",
        "template",
        "music",
        "lunch",
        "keyboard",
        "print",
        "timezone",
        "weekly",
        "daily",
    ]
    rng = random.Random(14)
    now = int(time.time())

    def unit(dims: int = VECTOR_DIMS) -> bytes:
        values = [rng.gauss(0, 1) for _ in range(dims)]
        norm = math.sqrt(sum(v * v for v in values))
        return array("f", (v / norm for v in values)).tobytes()

    with closing(sqlite3.connect(path)) as db, db:
        db.executemany(
            "INSERT INTO memory_record (owner, scope, origin, approved, text, created, "
            "expires, app_version) VALUES ('operator', 'preference', 'operator_entry', 1, ?, ?, "
            "NULL, '0.1.0')",
            [(" ".join(rng.choices(words, k=8)) + f" item {i}", now) for i in range(count)],
        )
        db.executemany(
            "INSERT INTO memory_vector (record_id, model, dims, vector) VALUES (?, ?, ?, ?)",
            [(i, MODEL, VECTOR_DIMS, unit()) for i in range(1, count + 1)],
        )

    real = OllamaEmbedder()

    class QueryOnly:
        model = MODEL

        def embed(self, texts):
            raise AssertionError("records are already indexed")

        def embed_query(self, query):
            return real.embed_query(query)

    lexical = MemoryStore(path).view(Scope.PREFERENCE)
    hybrid = MemoryStore(path, embedder=QueryOnly()).view(Scope.PREFERENCE)
    hybrid.search("warm up the model")
    timings = {"lexical": [], "hybrid": []}
    for query in QUERIES:
        for name, view in (("lexical", lexical), ("hybrid", hybrid)):
            start = time.perf_counter()
            view.search(query)
            timings[name].append((time.perf_counter() - start) * 1000)
    result = {
        "memory_lexical_p95_ms": p95(timings["lexical"]),
        "memory_hybrid_p95_ms": p95(timings["hybrid"]),
    }
    result["memory_search_p95_ms"] = max(result.values())
    return result


# Automation --------------------------------------------------------------------------------


def automation(folder: Path) -> dict:
    from apps.backend.automation.actions import Action
    from apps.backend.automation.runner import Runner
    from apps.backend.automation.schedule import Trigger
    from apps.backend.automation.store import JobStore

    clock = [time.time()]
    store = JobStore(folder / "tick.sqlite3", clock=lambda: clock[0])
    for index in range(100):
        store.add(
            f"Job {index}", Action.NOTIFY, {"message": "Synthetic"}, Trigger.INTERVAL,
            {"minutes": 5},
        )  # fmt: skip

    class Null:
        def show(self, notice) -> None:
            return None

    runner = Runner(store, Null(), clock=lambda: clock[0], flag=folder / "none.stop")
    idle, busy = [], []
    for _ in range(50):
        start = time.perf_counter()
        runner.tick()
        idle.append((time.perf_counter() - start) * 1000)
    clock[0] += 301
    while True:
        start = time.perf_counter()
        ran = runner.tick()
        if not ran:
            break
        busy.append((time.perf_counter() - start) * 1000)
    result = {
        "automation_idle_tick_p95_ms": p95(idle),
        "automation_busy_tick_p95_ms": p95(busy),
        "automation_busy_ticks": len(busy),
    }
    result["automation_tick_ms"] = max(
        result["automation_idle_tick_p95_ms"], result["automation_busy_tick_p95_ms"]
    )
    return result


def toasts(count: int = 3) -> dict:
    from apps.backend.automation.actions import Notice
    from apps.backend.automation.notify import ToastNotifier

    timings = []
    for index in range(count):
        start = time.perf_counter()
        ToastNotifier().show(Notice("Budget check", f"Synthetic toast {index + 1} of {count}"))
        timings.append((time.perf_counter() - start) * 1000)
    return {"toast_ms": max(timings)}


def idle_cpu(folder: Path, seconds: float) -> dict:
    from apps.backend.automation import __main__ as cli
    from apps.backend.realtime.resources import usage

    database = folder / "idle.sqlite3"
    args = ["--database", str(database), "--lock", str(folder / "idle.lock")]
    for index in range(100):
        cli.run(
            [*args, "add", f"Idle {index}", "--notify", "Synthetic", "--every", "60"],
            approve=lambda review: True,
        )
    runner = python("-m", "apps.backend.automation", *args, "--emergency",
                    str(folder / "idle.stop"), "run", "--notifier", "console")  # fmt: skip
    try:
        _await_line(runner, "Running due jobs")
        time.sleep(5)  # Leave interpreter start-up out of the measurement.
        first, start = usage(runner.pid)[1], time.perf_counter()
        time.sleep(seconds)
        last, wall = usage(runner.pid)[1], time.perf_counter() - start
    finally:
        runner.kill()
        runner.communicate(timeout=10)
    return {"idle_runner_cpu_percent": 100 * (last - first) / wall}


# Report ------------------------------------------------------------------------------------


def report(measured: dict) -> int:
    failures = 0
    print(f"\n{'Budget':<42} {'Limit':>10} {'Measured':>10}  Result")
    for key, (limit, label) in BUDGETS.items():
        value = measured.get(key)
        if value is None:
            failures += 1
            print(f"{label:<42} {limit:>10} {'-':>10}  NOT MEASURED")
            continue
        ok = value <= limit
        failures += not ok
        print(f"{label:<42} {limit:>10} {value:>10.1f}  {'PASS' if ok else 'FAIL'}")
    return failures


def main() -> int:
    options = argparse.ArgumentParser(description=__doc__)
    options.add_argument("--seconds", type=float, default=20.0, help="Real-time run length")
    options.add_argument("--runs", type=int, default=3, help="Real-time runs")
    options.add_argument("--idle", type=float, default=60.0, help="Idle runner seconds")
    options.add_argument("--base", type=Path, help="Folder for temporary files")
    options.add_argument("--json", type=Path, help="Also write all measurements here")
    args = options.parse_args()
    folder = Path(tempfile.mkdtemp(prefix="jarvis-budgets-", dir=args.base))
    measured: dict = {"machine": {"cpus": os.cpu_count(), "python": sys.version.split()[0]}}
    try:
        for name, step in (
            ("shared stop", lambda: stop_paths(folder)),
            ("automation", lambda: automation(folder)),
            ("toasts", toasts),
            ("idle runner", lambda: idle_cpu(folder, args.idle)),
            ("memory", lambda: memory(folder)),
            ("real-time engine", lambda: realtime(args.seconds, args.runs)),
        ):
            print(f"Measuring {name}…", flush=True)
            try:
                measured.update(step())
            except Exception as exc:  # noqa: BLE001 - report and continue with other budgets
                print(f"  {name} not measured: {type(exc).__name__}: {exc}", flush=True)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    details = {k: (round(v, 1) if isinstance(v, float) else v) for k, v in measured.items()}
    print(json.dumps(details, indent=1))
    if args.json:
        args.json.write_text(json.dumps(details, indent=1), encoding="utf-8")
    failures = report(measured)
    if not measured.get("engine_interrupt_checks_held", False):
        print("Real-time interruption checks did not all hold.")
        failures += 1
    print("All budgets met." if not failures else f"{failures} budgets failed or missing.")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
