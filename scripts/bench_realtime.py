"""Concurrent stream benchmark. No microphone, window capture or Windows control.

Screen reads display geometry. Audio recognizes synthesized speech in memory. Reasoning uses
the fixed command replies or, with --model, the approved local Ollama model. Actions go to an
in-memory recorder, never to the control gate. Run from the project root with -m.
"""

import argparse
import asyncio
import json
import os
from contextlib import aclosing
from datetime import datetime
from statistics import median
from time import monotonic, perf_counter

from apps.backend.realtime.engine import Discarded, Engine, Limit, Source
from apps.backend.realtime.resources import Sampler, descendants
from apps.backend.realtime.sources import (
    display_layout,
    layouts,
    synthetic_command,
    synthetic_commands,
)
from apps.backend.voice.session import reply

PHRASE = "what time is it"
QUESTION = "What is 17 plus 25? Reply with the number only."


async def think(command: str, model: bool) -> str:
    if not model:
        return reply(command, datetime.now())
    from apps.backend.inference import Ollama

    return (await Ollama().generate(QUESTION)).text


async def baseline(model: bool) -> dict:
    """Each source alone, sequentially, for comparison with the concurrent run."""
    timings: dict[str, list[float]] = {"screen": [], "audio": [], "reasoning": []}
    for _ in range(3):
        start = perf_counter()
        await display_layout()
        timings["screen"].append(perf_counter() - start)
    for _ in range(2):
        start = perf_counter()
        if await synthetic_command(PHRASE) != PHRASE:
            raise SystemExit("Synthetic speech was not recognized")
        timings["audio"].append(perf_counter() - start)
    start = perf_counter()
    await think(PHRASE, model)
    timings["reasoning"].append(perf_counter() - start)
    return {key: round(1000 * sum(v) / len(v), 1) for key, v in timings.items()}


async def run(seconds: float, model: bool, reasoning_age: float) -> dict:
    engine = Engine({Source.REASONING: Limit(2, reasoning_age)})
    recorded: list[object] = []
    thinking = asyncio.Event()
    sampler = Sampler()
    monitor = asyncio.create_task(sampler.run())
    try:
        print(json.dumps({"alone_mean_ms": await baseline(model)}), flush=True)

        async def screen():
            async with aclosing(layouts()) as stream:
                async for geometry in stream:
                    engine.observe(Source.SCREEN, geometry)

        async def audio():
            async with aclosing(synthetic_commands(PHRASE)) as stream:
                while True:
                    start = monotonic()
                    command = await anext(stream)
                    if command:
                        sample = engine.observe(Source.AUDIO, command, captured=start)
                        if sample is not None:
                            await engine.wait_removed(sample)

        async def reasoning():
            while True:
                heard = await engine.next(Source.AUDIO)
                thinking.set()
                try:
                    answer = await think(heard.payload, model)
                finally:
                    thinking.clear()
                # A slow answer inherits its input's age and epoch, so stale replies are dropped.
                engine.observe(Source.REASONING, answer, captured=heard.captured, epoch=heard.epoch)

        async def action():
            while True:
                answer = await engine.next(Source.REASONING)
                basis = engine.latest(Source.SCREEN)
                if basis is None:
                    continue
                try:
                    proposal = engine.propose(("note", answer.sequence), basis)
                    await engine.dispatch(
                        proposal, lambda _abort, p=proposal: recorded.append(p.payload)
                    )
                except (Discarded, RuntimeError):
                    continue

        tasks = [engine.spawn(work) for work in (screen(), audio(), audio(), reasoning(), action())]
        start = perf_counter()
        await asyncio.sleep(seconds)
        load = perf_counter() - start
        failed = [type(t.exception()).__name__ for t in tasks if t.done() and t.exception()]
        if failed:
            raise SystemExit(f"Workers failed during load: {failed}")

        # Leave one proposal pending, then interrupt while workers are active.
        if model:
            await asyncio.wait_for(thinking.wait(), 30)
        held = engine.propose(
            ("held", 0), engine.latest(Source.SCREEN) or await fresh_screen(engine)
        )
        in_flight = thinking.is_set()
        cancelled_before = engine.stats[Source.ACTION].interrupted
        children = len(descendants(os.getpid()))
        before = len(recorded)
        quiet_ms = round(1000 * await engine.interrupt(), 1)
        try:
            await engine.dispatch(held, lambda _abort: recorded.append("held"))
            held_blocked = False
        except Discarded:
            held_blocked = True
        late = engine.observe(Source.REASONING, "late", epoch=engine.epoch - 1)
        await asyncio.sleep(0.3)
        report = {
            "load_s": round(load, 1),
            "model": model,
            "model_mib": await model_memory() if model else None,
            "reasoning_cancelled_in_flight": in_flight,
            "children_at_interrupt": children,
            "children_after_interrupt": len(descendants(os.getpid())),
            "interrupt_to_quiet_ms": quiet_ms,
            "pending_action_blocked": held_blocked,
            "pending_action_cancelled_by_interrupt": (
                engine.stats[Source.ACTION].interrupted - cancelled_before == 1
            ),
            "late_result_dropped": late is None,
            "actions_recorded": before,
            "actions_after_interrupt": len(recorded) - before,
            "resources": sampler.summary(),
            "streams": engine.report(),
        }
        print(json.dumps(report), flush=True)
        return report
    finally:
        monitor.cancel()
        await asyncio.gather(monitor, return_exceptions=True)


def summarize(reports: list[dict]) -> dict:
    """Median, minimum and maximum of key measures, plus whether every run held its checks."""
    measures = {
        "interrupt_to_quiet_ms": lambda r: r["interrupt_to_quiet_ms"],
        "peak_working_set_mib": lambda r: r["resources"]["peak_working_set_mib"],
        "observed_cpu_s": lambda r: r["resources"]["observed_cpu_s"],
        **{
            f"{source}_{key}": (lambda r, s=source, k=key: r["streams"][s].get(k))
            for source in ("screen", "audio", "reasoning", "action")
            for key in ("p50_ms", "p95_ms")
        },
        "reasoning_stale": lambda r: r["streams"]["reasoning"]["stale"],
        "reasoning_published": lambda r: r["streams"]["reasoning"]["published"],
    }
    summary = {}
    for name, read in measures.items():
        values = [v for v in map(read, reports) if v is not None]
        if values:
            summary[name] = {"median": median(values), "min": min(values), "max": max(values)}
    checks = (
        "pending_action_blocked",
        "pending_action_cancelled_by_interrupt",
        "late_result_dropped",
    )
    held = all(r[c] for r in reports for c in checks) and all(
        r["children_after_interrupt"] == 0 and r["actions_after_interrupt"] == 0 for r in reports
    )
    return {"runs": len(reports), "all_interrupt_checks_held": held, "summary": summary}


async def model_memory() -> int:
    """Resident size Ollama reports for the approved model. Outside this process tree."""
    import httpx

    from apps.backend.inference import MODEL

    async with httpx.AsyncClient(base_url="http://127.0.0.1:11434", trust_env=False) as client:
        response = await client.get("/api/ps")
        response.raise_for_status()
        sizes = [m["size"] for m in response.json()["models"] if m["name"] == MODEL]
        return round(sizes[0] / 2**20) if sizes else 0


async def fresh_screen(engine: Engine):
    """Observe and take one layout without yielding between the two steps."""
    engine.observe(Source.SCREEN, await display_layout())
    return engine.latest(Source.SCREEN)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=float, default=20.0)
    parser.add_argument("--model", action="store_true")
    parser.add_argument("--runs", type=int, default=1, help="Repeat and report medians")
    parser.add_argument(
        "--reasoning-age",
        type=float,
        default=10.0,
        help="Oldest usable answer in seconds, measured from the audio it answers",
    )
    options = parser.parse_args()
    if not 5 <= options.seconds <= 120:
        raise SystemExit("Choose 5–120 seconds")
    if not 1 <= options.runs <= 10:
        raise SystemExit("Choose 1–10 runs")
    reports = [
        asyncio.run(run(options.seconds, options.model, options.reasoning_age))
        for _ in range(options.runs)
    ]
    if options.runs > 1:
        print(json.dumps(summarize(reports)), flush=True)
