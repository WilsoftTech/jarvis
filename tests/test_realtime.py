"""Offline stream coordination tests. No Windows workers, devices or model services."""

import asyncio
import sys
import threading
from threading import Event

import pytest

from apps.backend.control.gate import Action, Denied, Gate, Target
from apps.backend.realtime.engine import Discarded, Engine, Limit, Source
from apps.backend.realtime.sources import await_worker, display_layout, synthetic_command


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def make(limits=None):
    clock = Clock()
    return Engine(limits, clock=clock), clock


def run(coro):
    return asyncio.run(coro)


def test_delivery_order_latency_and_private_repr():
    async def test():
        engine, clock = make()
        engine.observe(Source.AUDIO, "secret one", captured=99.5)
        engine.observe(Source.AUDIO, "secret two")
        first = await engine.next(Source.AUDIO)
        assert first.payload == "secret one" and "secret" not in repr(first)
        clock.now += 0.25
        assert (await engine.next(Source.AUDIO)).payload == "secret two"
        stats = engine.report()["audio"]
        assert stats["delivered"] == 2 and stats["max_ms"] == 500.0 and stats["p50_ms"] >= 250

    run(test())


def test_capacity_drops_oldest_and_latest_supersedes():
    engine, _ = make()
    for index in range(5):
        engine.observe(Source.SCREEN, index)
    assert engine.stats[Source.SCREEN].overflow == 3
    assert engine.latest(Source.SCREEN).payload == 4
    assert engine.stats[Source.SCREEN].superseded == 1
    assert engine.latest(Source.SCREEN) is None


def test_stale_observations_are_discarded_at_publish_and_delivery():
    engine, clock = make()
    assert engine.observe(Source.SCREEN, "old", captured=clock.now - 2) is None
    engine.observe(Source.SCREEN, "aging")
    clock.now += 1.6
    assert engine.latest(Source.SCREEN) is None
    assert engine.stats[Source.SCREEN].stale == 2
    with pytest.raises(ValueError):
        engine.observe(Source.SCREEN, "future", captured=clock.now + 1)
    with pytest.raises(ValueError):
        engine.observe(Source.ACTION, "not an observation")


def test_next_waits_for_a_later_observation():
    async def test():
        engine, _ = make()
        waiter = asyncio.create_task(engine.next(Source.REASONING))
        await asyncio.sleep(0)
        assert not waiter.done()
        engine.observe(Source.REASONING, "answer")
        assert (await asyncio.wait_for(waiter, 1)).payload == "answer"

    run(test())


def test_interrupt_cancels_workers_queues_and_pending_actions():
    async def test():
        engine, _ = make()
        cleaned = []
        hooks = []
        engine.on_interrupt(lambda: hooks.append("gate"))

        async def worker():
            try:
                await asyncio.sleep(60)
            finally:
                cleaned.append(True)

        engine.spawn(worker())
        heard = engine.observe(Source.AUDIO, "queued")
        screen = engine.observe(Source.SCREEN, "layout")
        held = engine.propose("note", screen)
        await asyncio.sleep(0)
        await engine.interrupt()
        assert cleaned == [True] and hooks == ["gate"] and engine.epoch == 1
        effects = []
        with pytest.raises(Discarded):
            await engine.dispatch(held, lambda _: effects.append(1))
        assert not effects
        late = engine.observe(Source.REASONING, "late", captured=heard.captured, epoch=heard.epoch)
        assert late is None
        with pytest.raises(Discarded):
            engine.propose("again", screen)
        report = engine.report()
        assert report["audio"]["interrupted"] == 1 and report["action"]["interrupted"] == 2
        assert report["reasoning"]["interrupted"] == 1 and report["active_workers"] == 0
        assert report["pending_actions"] == 0 and len(report["interrupt_ms"]) == 1

    run(test())


def test_interrupt_reports_a_worker_slower_than_the_grace_period():
    async def test():
        engine, _ = make()

        async def slow_cleanup():
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                await asyncio.sleep(0.2)
                raise

        task = engine.spawn(slow_cleanup())
        await asyncio.sleep(0)
        with pytest.raises(RuntimeError):
            await engine.interrupt(grace=0.05)
        await asyncio.gather(task, return_exceptions=True)
        assert task.cancelled()

    run(test())


def test_dispatch_rechecks_proposal_and_basis_age_and_single_use():
    async def test():
        engine, clock = make()
        effects = []
        screen = engine.observe(Source.SCREEN, "layout")
        first = engine.propose("one", screen)
        with pytest.raises(RuntimeError):
            engine.propose("two", screen)
        clock.now += 1.6  # basis older than the screen limit
        with pytest.raises(Discarded):
            await engine.dispatch(first, lambda _: effects.append(1))
        screen = engine.observe(Source.SCREEN, "layout")
        second = engine.propose("two", screen)
        clock.now += 1.0
        assert await engine.dispatch(second, lambda _: effects.append(2) or "done") == "done"
        with pytest.raises(Discarded):
            await engine.dispatch(second, lambda _: effects.append(3))
        engine.observe(Source.SCREEN, "x")
        third = engine.propose("three", engine.latest(Source.SCREEN))
        engine.withdraw(third)
        with pytest.raises(Discarded):
            await engine.dispatch(third, lambda _: effects.append(4))
        assert effects == [2]
        assert engine.stats[Source.ACTION].stale == 1

    run(test())


def test_proposal_expires_even_with_long_lived_basis():
    async def test():
        engine, clock = make({Source.ACTION: Limit(1, 0.5)})
        basis = engine.observe(Source.REASONING, "answer")
        proposal = engine.propose("note", basis)
        clock.now += 0.6
        with pytest.raises(Discarded):
            await engine.dispatch(proposal, lambda _: None)

    run(test())


def test_interrupt_cancels_a_pending_gate_review():
    async def test():
        class Driver:
            def __init__(self):
                self.effects = []

            def resolve(self, action):
                return Target(1, 2, 3, (0, 0, 9, 9), False)

            def perform(self, action, target, char, check):
                self.effects.append(action)

        driver = Driver()
        gate = Gate(driver, Event())
        engine = Engine()
        engine.on_interrupt(gate.cancel)
        review = gate.review(Action.CLICK)
        await engine.interrupt()
        with pytest.raises(Denied):
            gate.approve_once(review)
        assert not driver.effects

    run(test())


def test_worker_limit_and_validation():
    async def test():
        engine = Engine(max_tasks=1)
        engine.spawn(asyncio.sleep(10))

        async def extra():
            pass

        with pytest.raises(RuntimeError):
            engine.spawn(extra())
        await engine.interrupt()

    run(test())
    for bad in (0, 65, True):
        with pytest.raises(ValueError):
            Limit(bad, 1)
    for bad in (0, -1, 121, float("nan")):
        with pytest.raises(ValueError):
            Limit(1, bad)
    with pytest.raises(ValueError):
        Engine({"screen": "fast"})
    with pytest.raises(ValueError):
        Engine(max_tasks=0)


class FakeWorker:
    def __init__(self, request, result=None, block=False):
        self.request = request
        self.result = result
        self.cancelled = False
        self.release = threading.Event()
        if not block:
            self.release.set()
        self.thread = threading.Thread(target=self.release.wait)
        self.thread.start()

    def cancel(self):
        self.cancelled = True
        self.release.set()
        self.thread.join()


@pytest.mark.parametrize("removal", ["next", "latest", "overflow", "interrupt"])
def test_pull_producers_wait_for_their_own_sample(removal):
    async def exercise():
        engine = Engine({Source.AUDIO: Limit(2, 10)})
        first = engine.observe(Source.AUDIO, "same")
        second = engine.observe(Source.AUDIO, "same")
        a, b = [asyncio.create_task(engine.wait_removed(item)) for item in (first, second)]
        await asyncio.sleep(0)
        assert not a.done() and not b.done()
        if removal == "next":
            assert await engine.next(Source.AUDIO) is first
        elif removal == "latest":
            assert engine.latest(Source.AUDIO) is second
        elif removal == "overflow":
            engine.observe(Source.AUDIO, "new")
        else:
            await engine.interrupt()
        await asyncio.wait_for(a, 1)
        if removal in {"next", "overflow"}:
            assert not b.done()
            await engine.interrupt()
        await asyncio.wait_for(b, 1)

    run(exercise())


def test_worker_adapter_returns_layout_and_kills_on_cancel():
    async def test():
        made = []

        def ready(request):
            made.append(FakeWorker(request, {"displays": [{"x": 0}]}))
            return made[-1]

        assert await display_layout(factory=ready) == [{"x": 0}]
        assert made[0].request == {"action": "displays", "picker": 0}

        def blocked(request):
            made.append(FakeWorker(request, block=True))
            return made[-1]

        task = asyncio.create_task(await_worker({"action": "displays"}, factory=blocked))
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert made[-1].cancelled

        with pytest.raises(OSError):
            await display_layout(factory=lambda r: FakeWorker(r, {"error": True}))
        with pytest.raises(OSError):
            await display_layout(factory=lambda r: FakeWorker(r, {"displays": []}))

    run(test())


@pytest.mark.parametrize(
    "result,expected",
    [
        ({"text": "what time is it", "confidence": 0.9}, "what time is it"),
        ({"text": "what time is it", "confidence": 0.6}, ""),
        ({"text": "bad\x00", "confidence": 1}, ""),
    ],
)
def test_synthetic_command_uses_fixture_and_threshold(result, expected):
    calls = []

    async def speech(mode, ready, *, fixture):
        calls.append((mode, fixture))
        return result

    assert run(synthetic_command("what time is it", speech=speech)) == expected
    assert calls == [("command", "what time is it")]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows counters")
def test_resource_sampler_reads_own_process():
    from apps.backend.realtime.resources import Sampler, usage

    working, cpu = usage(__import__("os").getpid())
    assert working > 0 and cpu >= 0
    sampler = Sampler()
    sampler.sample()
    assert sampler.summary()["peak_working_set_mib"] > 0


def test_interrupt_aborts_a_running_dispatch_and_waits_for_it():
    async def test():
        engine = Engine()
        started = threading.Event()
        steps = []

        def perform(abort):
            started.set()
            for index in range(200):
                if abort.wait(0.01):
                    raise Denied
                steps.append(index)

        removed = engine.on_interrupt(lambda: steps.append("hook"))
        removed()
        proposal = engine.propose("type", engine.observe(Source.SCREEN, "pad"))
        running = asyncio.create_task(engine.dispatch(proposal, perform))
        await asyncio.to_thread(started.wait, 1)
        await asyncio.sleep(0.05)
        await engine.interrupt()
        assert engine.report()["active_dispatches"] == 0
        with pytest.raises(Denied):
            await running
        assert "hook" not in steps and 0 < len(steps) < 200

    run(test())


def test_coordinator_serves_threads_and_interrupts_from_another_thread():
    from apps.backend.realtime.coordinator import Coordinator

    coordinator = Coordinator()
    try:
        hooks = []
        remove = coordinator.watch(lambda: hooks.append(1))
        basis = coordinator.observe(Source.SCREEN, "pad")
        assert coordinator.dispatch(coordinator.propose("a", basis), lambda _: "ok") == "ok"
        started = threading.Event()
        outcome = []

        def perform(abort):
            started.set()
            if abort.wait(2):
                raise Denied
            return "finished"

        def worker():
            proposal = coordinator.propose("b", coordinator.observe(Source.SCREEN, "pad"))
            try:
                outcome.append(coordinator.dispatch(proposal, perform))
            except Denied:
                outcome.append("aborted")

        thread = threading.Thread(target=worker)
        thread.start()
        assert started.wait(2)
        coordinator.interrupt().result(2)
        thread.join(2)
        assert outcome == ["aborted"] and hooks == [1] and coordinator.epoch == 1
        remove()
        coordinator.interrupt().result(2)
        assert hooks == [1]
    finally:
        coordinator.close()
