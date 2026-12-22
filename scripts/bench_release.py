"""Phase 15 release benchmark. Measures an installed or built release image on this machine.

    uv run --locked python -B -m scripts.bench_release [--image DIR] [--version X.Y.Z]

The image defaults to the Tauri release folder of the last build, which holds the same
executable, app/ and runtime/ files the installer copies. Every run uses a temporary
per-user folder, never the real one. The answer check needs Ollama serving the approved
model. Exit code 1 means a budget failed or could not be measured.
"""

import argparse
import json
import math
import os
import random
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IMAGE = ROOT / "apps" / "desktop" / "src-tauri" / "target" / "release"
MIB = 1 << 20

# Agreed for Phase 15 on the Core Ultra 5 115U reference machine. Set before measuring.
BUDGETS = {
    "installer_mib": (40, "Signed installer size"),
    "installed_mib": (150, "Installed program files"),
    "verify_ms": (3000, "Integrity check of every program file, repeat runs"),
    "worker_start_p95_ms": (1000, "Desktop worker start p95, installed runtime"),
    "prepare_backup_ms": (2000, "Data backup on a release change, 10,000 memory records"),
    "answer_p95_ms": (3000, "Local Qwen answer p95 through the installed worker, warm"),
}


def p95(values: list[float]) -> float:
    ordered = sorted(values)
    return ordered[max(0, math.ceil(0.95 * len(ordered)) - 1)]


def size(paths: list[Path]) -> int:
    total = 0
    for path in paths:
        if path.is_file():
            total += path.stat().st_size
        else:
            total += sum(f.stat().st_size for f in path.rglob("*") if f.is_file())
    return total


def run(image: Path, local: Path, arguments: list[str], timeout=120):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("JARVIS")}
    env["LOCALAPPDATA"] = str(local)
    started = time.perf_counter()
    result = subprocess.run(
        [str(image / "runtime" / "python.exe"), "-E", "-s", "-B", *arguments],
        cwd=image / "app",
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=timeout,
        check=False,
    )
    elapsed = (time.perf_counter() - started) * 1000
    result.stdout = result.stdout.decode("utf-8", "replace")
    result.stderr = result.stderr.decode("utf-8", "replace")
    return result, elapsed


def ask_worker(image: Path, local: Path, question: str) -> tuple[int, str, float]:
    """One desktop turn as the shell runs it. Closing stdin would cancel, so keep it open."""
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("JARVIS")}
    env["LOCALAPPDATA"] = str(local)
    started = time.perf_counter()
    worker = subprocess.Popen(
        [str(image / "runtime" / "python.exe"), "-E", "-s", "-B", "-m", "apps.backend.desktop"],
        cwd=image / "app",
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )
    try:
        worker.stdin.write(question.encode("utf-8") + b"\n")
        worker.stdin.flush()
        reply = worker.stdout.read()
        code = worker.wait(120)
    finally:
        worker.stdin.close()
        if worker.poll() is None:
            worker.kill()
    return code, reply.decode("utf-8", "replace"), (time.perf_counter() - started) * 1000


def seed_memory(path: Path, records: int) -> None:
    """A full-size synthetic memory file: 10,000 records with 512-value vectors."""
    from array import array

    path.parent.mkdir(parents=True, exist_ok=True)
    rng = random.Random(15)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE note (id INTEGER PRIMARY KEY, text TEXT, vector BLOB)")
        db.executemany(
            "INSERT INTO note (text, vector) VALUES (?, ?)",
            (
                (
                    f"Synthetic preference {n} " + "x" * 120,
                    array("f", (rng.uniform(-1, 1) for _ in range(512))).tobytes(),
                )
                for n in range(records)
            ),
        )


def measure(image: Path, version: str, ask: bool) -> dict:
    found: dict[str, float] = {}
    installer = ROOT / "build" / "release" / version / f"JARVIS_{version}_x64-setup.exe"
    if installer.is_file():
        found["installer_mib"] = installer.stat().st_size / MIB
    exe = image / "jarvis-desktop.exe"
    found["installed_mib"] = size([exe, image / "app", image / "runtime"]) / MIB
    with tempfile.TemporaryDirectory(prefix="jarvis-bench-release-") as scratch:
        local = Path(scratch)
        times = []
        for _ in range(4):
            result, ms = run(image, local, ["-m", "apps.backend.release", "verify"])
            if result.returncode:
                raise SystemExit("The release image does not match its manifest")
            times.append(ms)
        # The first read of new files includes the antivirus scan. Budget the repeat runs.
        print(f"Integrity check, first run: {times[0]:,.0f} ms")
        found["verify_ms"] = max(times[1:])

        times = []
        for _ in range(11):
            result, ms = run(image, local, ["-c", "import apps.backend.desktop"])
            if result.returncode:
                raise SystemExit("The installed runtime cannot import the desktop worker")
            times.append(ms)
        found["worker_start_p95_ms"] = p95(times[1:])

        home = local / "com.wilsoftlabs.jarvis"
        seed_memory(home / "data" / "memory.sqlite3", 10_000)
        (home / "data" / "format.json").write_text(
            json.dumps({"format": 1, "version": "0.0.1"}), encoding="utf-8"
        )
        result, ms = run(image, local, ["-m", "apps.backend.release", "prepare"])
        if result.returncode or "saved as" not in result.stdout:
            raise SystemExit("Prepare did not back up the data")
        found["prepare_backup_ms"] = ms

        if ask:
            times = []
            for attempt in range(6):
                code, reply, ms = ask_worker(image, local, "Reply with one word: ready")
                if code or not reply.strip():
                    print(
                        "The installed worker could not answer. Is Ollama serving qwen3-vl:2b-instruct?"
                    )
                    break
                if attempt:  # The first run loads the model.
                    times.append(ms)
            if len(times) == 5:
                found["answer_p95_ms"] = p95(times)
    return found


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--image", type=Path, default=IMAGE)
    parser.add_argument("--version")
    parser.add_argument("--no-model", action="store_true", help="Skip the answer budget")
    options = parser.parse_args(arguments)
    image = options.image.resolve()
    manifest = image / "app" / "release.json"
    if not manifest.is_file() or not (image / "runtime" / "python.exe").is_file():
        print("No release image. Run scripts/build_release.py first.", file=sys.stderr)
        return 1
    version = options.version or json.loads(manifest.read_text(encoding="utf-8"))["version"]
    found = measure(image, version, not options.no_model)
    failed = 0
    print(f"JARVIS {version} release benchmark on this machine")
    for key, (limit, label) in BUDGETS.items():
        if key not in found:
            if key == "answer_p95_ms" and options.no_model:
                print(f"SKIP  {label}")
                continue
            failed += 1
            print(f"FAIL  {label}: not measured")
            continue
        unit = "MiB" if key.endswith("mib") else "ms"
        ok = found[key] <= limit
        failed += not ok
        print(f"{'PASS' if ok else 'FAIL'}  {label}: {found[key]:,.0f} {unit} (budget {limit:,})")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
