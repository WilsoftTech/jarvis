"""Measure the desktop view's cost in the real WebView2.

Test-only. Launches the debug desktop build with a temporary loopback remote-debugging port,
set through WebView2's documented WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS for this process only,
then reports CPU of every WebView2 process and WebGL draws per second for each quality mode at
idle. With --answers it also times warm local Qwen answers from the Approve click, with the
animated core against the still core. The stored display preference is restored afterwards.

Exit JARVIS first: the build needs the per-user instance lock. Requires local Ollama for
--answers. Run from the repository root after building the desktop:

    uv run --locked --extra browser python -B -m scripts.measure_view --answers 12
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from playwright.sync_api import CDPSession, Page, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
EXE = ROOT / "apps" / "desktop" / "src-tauri" / "target" / "debug" / "jarvis-desktop.exe"
PORT = 9333
KEY = "jarvis.view.v1"
QUESTION = "Reply with just the word hello."
COUNT_DRAWS = """(() => { window.__draws = 0;
  for (const C of [WebGLRenderingContext, WebGL2RenderingContext])
    for (const f of ['drawArrays', 'drawElements']) {
      const original = C.prototype[f];
      C.prototype[f] = function (...a) { window.__draws++; return original.apply(this, a); };
    } })();"""


def cpu_by_type(cdp: CDPSession) -> dict[str, float]:
    totals: dict[str, float] = {}
    for p in cdp.send("SystemInfo.getProcessInfo")["processInfo"]:
        totals[p["type"]] = totals.get(p["type"], 0.0) + p["cpuTime"]
    return totals


def use(page: Page, quality: str, motion: str) -> None:
    settings = {"route": "local", "quality": quality, "startup": False, "motion": motion}
    page.evaluate("([k, s]) => localStorage.setItem(k, s)", [KEY, json.dumps(settings)])
    page.reload()
    page.wait_for_selector("input[aria-label='Ask JARVIS']")


def idle(page: Page, cdp: CDPSession, quality: str, motion: str, seconds: float) -> str:
    use(page, quality, motion)
    page.wait_for_timeout(4000)  # past the 2.5 s settle
    draws, before, start = page.evaluate("window.__draws"), cpu_by_type(cdp), time.perf_counter()
    states: set[str] = set()
    end = start + seconds
    while time.perf_counter() < end:
        page.wait_for_timeout(1000)
        states.add(page.locator("main").get_attribute("data-core") or "?")
    elapsed = time.perf_counter() - start
    after = cpu_by_type(cdp)
    per = {k: 100 * (after[k] - before.get(k, 0.0)) / elapsed for k in after}
    rate = (page.evaluate("window.__draws") - draws) / elapsed
    mode = page.locator(".core").get_attribute("data-mode")
    return (
        f"{quality:<11} {motion:<6} {mode:<8} states {','.join(sorted(states)):<6}"
        f" draws/s {rate:6.1f}  WebView2 {sum(per.values()):5.1f} %"
        f" (GPU {per.get('GPU', 0):.1f}, renderer {per.get('renderer', 0):.1f})"
    )


def answer(page: Page) -> float | None:
    page.fill("input[aria-label='Ask JARVIS']", QUESTION)
    page.click("button:has-text('Review')")
    try:
        page.locator("button", has_text="Approve once").wait_for(timeout=10000)
    except Exception:
        print(
            "   no review:",
            page.locator("h1").inner_text(),
            "|",
            page.locator(".toast").all_inner_texts(),
        )
        raise
    page.wait_for_function(
        "() => [...document.querySelectorAll('button')].some(b => b.textContent === 'Approve once' && !b.disabled)"
    )
    start = time.perf_counter()
    page.locator("button", has_text="Approve once").click()
    page.wait_for_function(
        "() => ['Local response', 'Request unavailable'].includes(document.querySelector('h1')?.textContent)",
        timeout=90000,
    )
    ok = page.locator("h1").inner_text() == "Local response"
    return (time.perf_counter() - start) * 1000 if ok else None


def answers(page: Page, count: int) -> None:
    times: dict[str, list[float]] = {"animated": [], "still": []}
    per_block = max(1, count // 3)
    for block in range(3):
        for name, motion in [("animated", "system"), ("still", "reduce")]:
            use(page, "performance", motion)
            page.wait_for_timeout(2500)
            if block == 0 and name == "animated":
                answer(page)  # warm-up, discarded
            for _ in range(per_block):
                ms = answer(page)
                if ms is not None:
                    times[name].append(ms)
                page.wait_for_timeout(500)
    for name, values in times.items():
        if not values:
            print(f"ANSWER   {name:<9} no successful answers")
            continue
        values.sort()
        p95 = values[min(len(values) - 1, round(0.95 * (len(values) - 1)))]
        print(
            f"ANSWER   {name:<9} n={len(values)} median {statistics.median(values):5.0f} ms  p95 {p95:5.0f} ms"
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--exe", type=Path, default=EXE)
    parser.add_argument("--seconds", type=float, default=15)
    parser.add_argument("--answers", type=int, default=0, help="Qwen answers per side, 0 to skip")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if not args.exe.is_file():
        print("Build the desktop first: scripts/desktop.ps1 -BuildOnly")
        return 2
    extra = f"--remote-debugging-port={PORT} --remote-allow-origins=http://127.0.0.1"
    env = dict(os.environ, WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=extra)
    proc = subprocess.Popen([str(args.exe)], cwd=ROOT, env=env)
    saved: Any = None
    try:
        time.sleep(8)
        if proc.poll() is not None:
            print("The desktop exited. Exit JARVIS from the tray first.")
            return 2
        with sync_playwright() as pw:
            browser = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{PORT}")
            context = browser.contexts[0]
            page = context.pages[0]
            context.add_init_script(COUNT_DRAWS)
            saved = page.evaluate("k => localStorage.getItem(k)", KEY)
            # An opted-in launch can already be listening. Mute just this benchmark
            # session before reloading the view, preserving the startup preference.
            if page.locator(".handsfree").is_visible():
                page.locator("footer .mic.live").click()
                page.locator(".handsfree").wait_for(state="detached", timeout=10000)
            cdp = browser.new_browser_cdp_session()
            print(f"Device pixel ratio {page.evaluate('devicePixelRatio')}")
            try:
                for quality, motion in [
                    ("performance", "reduce"),
                    ("performance", "system"),
                    ("balanced", "system"),
                    ("cinematic", "system"),
                ]:
                    print("IDLE     " + idle(page, cdp, quality, motion, args.seconds), flush=True)
                if args.answers:
                    answers(page, args.answers)
            finally:
                if saved is None:
                    page.evaluate("k => localStorage.removeItem(k)", KEY)
                else:
                    page.evaluate("([k, s]) => localStorage.setItem(k, s)", [KEY, saved])
            browser.close()
    finally:
        subprocess.run(
            ["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, check=False
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
