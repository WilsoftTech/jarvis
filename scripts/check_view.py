"""Check the built desktop view in headless Edge against a stub host.

Test-only. It serves apps/desktop/dist on a fake origin and replaces the Tauri IPC with a stub,
so every host state can be shown without the Rust host, Ollama or the microphone. The shipped
view is not changed. Screenshots go to --out.

Run after `npm run build` in apps/desktop:

    uv run --locked --extra browser python -B -m scripts.check_view --out <folder>
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import statistics
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from playwright.sync_api import Browser, Page, Route, sync_playwright
from playwright.sync_api import TimeoutError as PlaywrightTimeout

DIST = Path(__file__).resolve().parents[1] / "apps" / "desktop" / "dist"
ORIGIN = "http://jarvis.test"
_served = [DIST]  # the build being checked, replaced by --dist

STUB = """
window.__host = {snapshot: ["ready", 0, ""], voice: ["off", 0, "", "", false],
  task: ["off", 0, [], 0, ""], fail: false, calls: []};
window.__TAURI_INTERNALS__ = {invoke: async (cmd, args) => {
  const h = window.__host;
  if (cmd === "credential") {
    const {provider, action} = args;
    h.keys ??= {};
    if (action === "check") {
      (h.checks ??= []).push(provider);
      if (args.key.endsWith("rejected")) return "invalid";
      if (args.key.endsWith("slow")) await new Promise(r => setTimeout(r, 650));
      return "valid\\ngpt-5-mini\\ngpt-5";
    }
    if (action === "save") h.keys[provider] = true;
    if (action === "remove") delete h.keys[provider];
    return h.keys[provider] ? "saved" : "missing";
  }
  h.calls.push([cmd, args ?? null]);
  if (h.hang) await new Promise(() => {});
  if (h.fail) throw new Error("unavailable");
  if (cmd in h) return h[cmd];
  return ["listen", "handsfree", "propose", "act", "step"].includes(cmd) ? true : null;
}};
"""

QUESTION = "What is the capital of France?"
STEPS = [
    ["Open Notepad", "ok", ""],
    ["Type “hello” into the editor", "review", ""],
    ["Read the window title", "waiting", ""],
]

# name, host state, expected status label
STATES: list[tuple[str, dict[str, Any], str]] = [
    ("idle", {}, "Standby"),
    ("review", {"snapshot": ["review", 3, QUESTION]}, "Awaiting approval"),
    ("thinking", {"snapshot": ["running", 3, QUESTION]}, "Processing"),
    (
        "answer",
        {"snapshot": ["answer", 3, "Paris is the capital of France. It sits on the Seine."]},
        "Complete",
    ),
    ("opening", {"voice": ["opening", 1, "", "", False]}, "Preparing"),
    ("wake", {"voice": ["wake", 1, "", "", False]}, "Listening"),
    ("listening", {"voice": ["listening", 1, "", "", False]}, "Listening"),
    ("speaking", {"voice": ["speaking", 1, "", "", True]}, "Speaking"),
    ("transcribing", {"voice": ["transcribing", 1, "", "", False]}, "Processing"),
    ("looking", {"voice": ["looking", 1, "", "", False]}, "Processing"),
    (
        "transcription_failure",
        {
            "voice": [
                "off",
                2,
                "notice",
                "Transcription stopped. Press Talk for a shorter question or type it instead.",
                False,
            ]
        },
        "Standby",
    ),
    ("task_planning", {"task": ["planning", 1, [], 0, ""]}, "Processing"),
    ("task_review", {"task": ["running", 1, STEPS, 2, ""]}, "Awaiting approval"),
    (
        "task_running",
        {"task": ["running", 1, [STEPS[0], [STEPS[1][0], "running", ""], STEPS[2]], 0, ""]},
        "Executing",
    ),
    (
        "task_failed",
        {
            "task": [
                "off",
                1,
                [STEPS[0], [STEPS[1][0], "failed", "The field was not empty"], STEPS[2]],
                0,
                "Stopped after a failed step.",
            ]
        },
        "Attention",
    ),
    ("stopped", {"snapshot": ["stopped", 0, ""]}, "Attention"),
    ("unavailable", {"snapshot": ["unavailable", 0, ""]}, "Attention"),
    ("disconnected", {"fail": True}, "Disconnected"),
]


class Checks:
    def __init__(self) -> None:
        self.failed = 0

    def check(self, name: str, ok: bool, detail: str = "") -> None:
        if not ok:
            self.failed += 1
        print(f"{'PASS' if ok else 'FAIL'}  {name}{'  · ' + detail if detail else ''}")


def serve(route: Route) -> None:
    path = route.request.url.removeprefix(ORIGIN).split("?")[0].lstrip("/") or "index.html"
    root = _served[0]
    file = (root / path).resolve()
    if root not in file.parents or not file.is_file():
        route.fulfill(status=404, body="")
        return
    kind = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
    if file.suffix == ".js":
        kind = "text/javascript"
    route.fulfill(status=200, body=file.read_bytes(), headers={"content-type": kind})


def open_view(
    browser: Browser,
    size: tuple[int, int],
    settings: dict[str, Any],
    reduced: bool = False,
    initial: dict[str, Any] | None = None,
) -> Page:
    page = browser.new_page(viewport={"width": size[0], "height": size[1]}, device_scale_factor=1)
    if reduced:
        page.emulate_media(reduced_motion="reduce")
    settings = {"route": "local", **settings}
    page.add_init_script(STUB + f"Object.assign(window.__host, {json.dumps(initial or {})});")
    page.add_init_script(
        f"if (!localStorage.getItem('jarvis.view.v1')) localStorage.setItem('jarvis.view.v1', {json.dumps(json.dumps(settings))})"
    )
    page.route(f"{ORIGIN}/**", serve)
    page.goto(f"{ORIGIN}/index.html")
    page.wait_for_selector("#root > *")
    return page


def set_host(page: Page, state: dict[str, Any]) -> None:
    page.evaluate(
        """s => { Object.assign(window.__host, {snapshot: ["ready", 0, ""],
          voice: ["off", 0, "", "", false], task: ["off", 0, [], 0, ""], fail: false}, s); }""",
        state,
    )
    page.wait_for_timeout(450)
    # On a slow machine the previous panel can still be leaving.
    page.wait_for_function("document.querySelectorAll('.home').length <= 1", timeout=10000)


def status(page: Page) -> str:
    return page.locator(".status").inner_text().split("\n")[0].strip().lower()


def fits(page: Page) -> tuple[bool, str]:
    return page.evaluate(
        """() => {
          const doc = document.documentElement, issues = [];
          if (doc.scrollWidth > innerWidth) issues.push('horizontal overflow ' + doc.scrollWidth);
          for (const sel of ['footer .stop', 'footer .mic', 'header .dismiss']) {
            const r = document.querySelector(sel)?.getBoundingClientRect();
            if (!r || r.bottom > innerHeight || r.right > innerWidth || r.top < 0 || r.height < 20)
              issues.push(sel + ' not fully visible');
          }
          for (const el of document.querySelectorAll('button, input, h1, p, li')) {
            const r = el.getBoundingClientRect();
            if (r.width && r.right > innerWidth + 0.5) issues.push('clipped ' + el.tagName + ' ' + el.textContent.slice(0, 20));
          }
          return [issues.length === 0, issues.join('; ')];
        }"""
    )


def run_states(browser: Browser, out: Path, checks: Checks) -> None:
    for size in [(442, 640), (380, 540)]:
        page = open_view(
            browser, size, {"quality": "balanced", "startup": False, "motion": "system"}
        )
        page.wait_for_timeout(900)
        for name, state, label in STATES:
            set_host(page, state)
            page.wait_for_timeout(500 if size[0] == 442 else 150)
            got = status(page)
            checks.check(f"{size[0]}x{size[1]} {name} shows {label}", got == label.lower(), got)
            if name == "transcription_failure":
                notice = page.locator(".heard")
                checks.check(
                    f"{size[0]}x{size[1]} recovery notice visible without a draft",
                    notice.is_visible()
                    and notice.inner_text() == state["voice"][3]
                    and notice.evaluate(
                        "el => el.scrollHeight <= el.clientHeight && el.getBoundingClientRect().bottom <= innerHeight"
                    )
                    and page.get_by_label("Ask JARVIS", exact=True).input_value() == "",
                )
            expected = {
                "opening": "Opening microphone…",
                "wake": "Say “Hey Jarvis”",
                "listening": "Speak now",
                "transcribing": "Processing…",
            }.get(name)
            if expected:
                heading = page.locator(".home h1")
                checks.check(
                    f"{size[0]}x{size[1]} {name} cue visible",
                    heading.inner_text() == expected
                    and heading.evaluate(
                        "el => el.getBoundingClientRect().bottom <= el.parentElement.getBoundingClientRect().bottom + 1"
                    ),
                )
            ok, issues = fits(page)
            checks.check(f"{size[0]}x{size[1]} {name} fits the window", ok, issues)
            page.screenshot(path=out / f"{size[0]}x{size[1]}-{name}.png")
        check_dictation(page, size, out, checks)
        check_talk(page, size, out, checks)
        check_handsfree(page, size, out, checks)
        page.locator(".wakeCard").click()
        checks.check(
            f"{size[0]} home enables automatic voice",
            page.evaluate("JSON.parse(localStorage.getItem('jarvis.view.v1')).autoListen")
            and page.evaluate("window.__host.calls.filter(([c]) => c === 'handsfree').length") == 2,
        )
        page.close()

    for name, initial, expected in [
        ("ready", {}, 1),
        ("muted", {"voice": ["off", 1, "", "", False]}, 0),
        ("stopped", {"snapshot": ["stopped", 0, ""]}, 0),
        ("refused", {"handsfree": False}, 1),
        ("offline", {"fail": True}, 0),
    ]:
        page = open_view(
            browser, (380, 540), {"startup": False, "autoListen": True}, initial=initial
        )
        page.wait_for_timeout(500)
        if name == "ready":
            set_host(page, {"voice": ["wake", 1, "", "", False, None, "", True]})
            page.locator("footer .mic").click()
        set_host(page, {})
        checks.check(
            f"automatic voice {name} respects first poll and never retries",
            page.evaluate("window.__host.calls.filter(([c]) => c === 'handsfree').length")
            == expected
            and not page.locator(".handsfree").count(),
        )
        page.close()


def check_dictation(page: Page, size: tuple[int, int], out: Path, checks: Checks) -> None:
    label = f"{size[0]}x{size[1]} dictation"
    box = page.get_by_label("Ask JARVIS", exact=True)
    review = page.locator("form .primary")
    task = page.locator("form .doIt")
    talk = page.locator("footer .mic")
    preview = page.get_by_label("Dictated text")
    set_host(page, {"voice": ["off", 10, "question", QUESTION, False]})
    checks.check(f"{label} fills empty draft", box.input_value() == QUESTION)
    set_host(page, {"voice": ["listening", 11, "", "", False]})
    box.fill("Typed while listening")
    checks.check(
        f"{label} blocks submission during capture", review.is_hidden() and task.is_hidden()
    )
    spoken = "How many days are in a week?"
    set_host(page, {"voice": ["off", 11, "question", spoken, False]})
    checks.check(
        f"{label} holds both texts",
        box.input_value() == "Typed while listening"
        and preview.inner_text() == spoken
        and review.is_disabled()
        and task.is_disabled()
        and talk.is_disabled(),
    )
    page.screenshot(path=out / f"{size[0]}x{size[1]}-choose-draft.png")
    box.fill("Edited again")
    box.press("Enter")
    page.get_by_text("Keep draft", exact=True).click()
    page.wait_for_timeout(450)
    checks.check(
        f"{label} keeps latest edits", box.input_value() == "Edited again" and review.is_enabled()
    )
    long_text = "a" * 1024
    set_host(page, {"voice": ["off", 12, "question", long_text, False]})
    ok, issues = fits(page)
    checks.check(
        f"{label} long preview scrolls",
        ok and preview.evaluate("el => el.clientHeight > 20 && el.scrollHeight > el.clientHeight"),
        issues,
    )
    page.get_by_text("Use dictation", exact=True).click()
    checks.check(f"{label} replaces only by choice", box.input_value() == long_text)
    set_host(page, {"voice": ["off", 13, "question", spoken, False]})
    set_host(page, {"snapshot": ["stopped", 1, ""]})
    set_host(page, {"voice": ["off", 13, "question", spoken, False]})
    checks.check(f"{label} stop clears both texts", box.input_value() == "" and not preview.count())
    box.fill("Unsaved draft")
    set_host(page, {"voice": ["off", 14, "question", spoken, False]})
    page.evaluate("""() => {
        Object.defineProperty(document, 'hidden', {value: true, configurable: true});
        document.dispatchEvent(new Event('visibilitychange'));
    }""")
    set_host(page, {"voice": ["off", 15, "question", "Late transcript", False]})
    page.evaluate("""() => {
        delete document.hidden;
        document.dispatchEvent(new Event('visibilitychange'));
    }""")
    page.wait_for_timeout(450)
    checks.check(
        f"{label} hiding discards drafts and late results",
        box.input_value() == "" and not preview.count(),
    )
    checks.check(
        f"{label} never sends or acts",
        page.evaluate(
            "() => !window.__host.calls.some(([cmd]) => ['propose','act','decide','step','listen'].includes(cmd))"
        ),
    )


def check_talk(page: Page, size: tuple[int, int], out: Path, checks: Checks) -> None:
    label = f"{size[0]}x{size[1]} Talk"
    toggle = page.get_by_label("Require “Hey Jarvis”")
    box = page.get_by_label("Ask JARVIS", exact=True)
    box.fill("Unsent draft")
    set_host(page, {"voice": ["speaking", 16, "", "", False, None, ""]})
    checks.check(
        f"{label} no approval during voice",
        page.locator("form .primary").is_hidden() and not page.locator(".approve").count(),
    )
    set_host(page, {"voice": ["off", 16, "reply", "Answer " * 45, False, None, "Spoken question"]})
    checks.check(
        f"{label} answer keeps typed draft",
        box.input_value() == "Unsent draft"
        and page.locator(".heard").is_visible()
        and fits(page)[0]
        and page.evaluate(
            "() => !window.__host.calls.some(([cmd]) => ['propose','act','decide','step'].includes(cmd))"
        ),
    )
    box.fill("")
    for wake in (False, True):
        if wake:
            toggle.check()
        page.locator("footer .mic").click()
        stage = "wake" if wake else "listening"
        set_host(page, {"voice": [stage, 16, "", "", False, 39, ""]})
        checks.check(
            f"{label} {stage} level",
            toggle.is_disabled()
            and page.locator("meter").evaluate("m => m.value === 39 && m.offsetHeight > 0")
            and fits(page)[0],
        )
        page.screenshot(path=out / f"{size[0]}x{size[1]}-{stage}-meter.png")
        set_host(page, {"voice": ["off", 16, "notice", "Try again", False, None, "x" * 96]})
        checks.check(
            f"{label} preview only",
            page.locator(".preview").is_visible()
            and not page.locator("meter").count()
            and not page.locator("form input").input_value()
            and fits(page)[0],
        )
        set_host(page, {})
        checks.check(f"{label} preview cleared", not page.locator(".preview").count())
    checks.check(
        f"{label} direct by default, optional wake",
        page.evaluate(
            "() => window.__host.calls.filter(([cmd])=>cmd==='listen').map(([,args])=>args.wake)"
        )
        == [False, True],
    )


def check_handsfree(page: Page, size: tuple[int, int], out: Path, checks: Checks) -> None:
    label = f"{size[0]}x{size[1]} hands-free"
    page.get_by_label("Settings", exact=True).click()
    toggle = page.get_by_label("Hands-free", exact=True)
    checks.check(
        f"{label} off on startup",
        not toggle.is_checked()
        and page.evaluate("() => !window.__host.calls.some(([cmd])=>cmd==='handsfree')"),
    )
    # The host owns the checkbox state, so a click only requests the mode.
    toggle.click()
    set_host(page, {"voice": ["wake", 18, "", "", False, 17, "", True]})
    checks.check(
        f"{label} armed",
        page.locator(".handsfree").is_visible()
        and page.locator("meter").evaluate("m => m.value === 17 && m.offsetHeight > 0")
        and "Yes?" in page.locator(".home p").inner_text()
        and page.locator(".home").evaluate("el => el.scrollHeight <= el.clientHeight + 1")
        and fits(page)[0],
    )
    page.screenshot(path=out / f"{size[0]}x{size[1]}-handsfree.png")
    page.locator("footer .mic").click()
    set_host(page, {})
    checks.check(
        f"{label} one start and mute",
        not page.locator(".handsfree").count()
        and page.evaluate(
            "() => window.__host.calls.filter(([cmd])=>['handsfree','mute'].includes(cmd)).map(([cmd])=>cmd)"
        )
        == ["handsfree", "mute"],
    )


def run_models(browser: Browser, out: Path, checks: Checks) -> None:
    for size in [(380, 540), (442, 640)]:
        page = open_view(browser, size, {"route": None, "startup": False})
        page.on("pageerror", lambda _: checks.check("no model picker script error", False))
        page.get_by_text("Choose your model").wait_for()
        page.screenshot(path=out / f"{size[0]}x{size[1]}-welcome.png")
        page.get_by_role("button", name="API Open or closed").click()
        key = page.get_by_label("API key", exact=True)

        def paste(value: str, key=key) -> None:
            key.evaluate(
                """(el, value) => {
                const clipboardData = new DataTransfer();
                clipboardData.setData("text/plain", value);
                el.dispatchEvent(new ClipboardEvent("paste", {clipboardData, bubbles:true, cancelable:true}));
            }""",
                value,
            )

        paste("sk-ambiguous-synthetic-value")
        checks.check(
            f"{size} never guesses for ambiguous keys",
            page.evaluate("!window.__host.checks")
            and page.get_by_text("Confirm the provider", exact=False).is_visible(),
        )
        page.get_by_label("Provider", exact=True).select_option("deepseek")
        page.get_by_text("Check with DeepSeek").click()
        page.get_by_text("Key verified", exact=False).wait_for()
        paste("sk-ant-api03-synthetic-slow")
        paste("sk-proj-synthetic-rejected")
        page.get_by_text("Key rejected", exact=False).wait_for()
        page.wait_for_timeout(750)
        checks.check(
            f"{size} invalid key stays rejected after stale success",
            key.get_attribute("aria-invalid") == "true"
            and not page.get_by_text("Save key and use model").count(),
        )
        paste("  sk-proj-synthetic-example-test-key  ")
        page.get_by_text("Key verified", exact=False).wait_for()
        checks.check(
            f"{size} pasted key detects provider and model",
            page.get_by_label("Provider", exact=True).input_value() == "openai"
            and page.get_by_label("Model", exact=True).input_value() == "gpt-5-mini"
            and page.evaluate("window.__host.checks")
            == ["deepseek", "anthropic", "openai", "openai"]
            and key.evaluate("el => getComputedStyle(el).borderTopColor") == "rgb(52, 211, 153)",
        )
        page.screenshot(path=out / f"{size[0]}x{size[1]}-provider.png")
        page.get_by_text("Save key and use model").click()
        page.get_by_label("Ask JARVIS").wait_for()
        page.reload()
        page.get_by_label("Ask JARVIS").wait_for()
        page.evaluate("window.__host.keys = { openai: true }")
        page.get_by_label("Ask JARVIS").fill(QUESTION)
        page.locator("form .primary").click()
        route = "openai/gpt-5-mini"
        checks.check(
            f"{size} model choice keeps key out of preferences",
            page.evaluate("JSON.parse(localStorage.getItem('jarvis.view.v1')).route") == route
            and "example-test-key" not in page.evaluate("JSON.stringify(localStorage)")
            and page.evaluate("window.__host.calls.find(([c]) => c === 'propose')[1].route")
            == route,
        )
        set_host(page, {"snapshot": ["review", 3, QUESTION, route]})
        page.get_by_label("Settings", exact=True).click()
        page.get_by_text("Key saved on this PC", exact=False).first.wait_for()
        page.get_by_role("button", name="Local Open weights").click()
        page.get_by_role("button", name="Use local Qwen").click()
        page.get_by_text("Send once").click()
        checks.check(
            f"{size} pending send retains reviewed destination",
            page.evaluate("window.__host.calls.find(([c]) => c === 'decide')[1].route") == route
            and page.evaluate("JSON.parse(localStorage.getItem('jarvis.view.v1')).route")
            == "local",
        )
        page.close()


def renderer_name(page: Page) -> str | None:
    """Reads the browser's own renderer, independently of the view's classification."""
    return page.evaluate(
        """() => {
          const canvas = document.createElement("canvas");
          const gl = canvas.getContext("webgl2") ?? canvas.getContext("webgl");
          if (!gl) return null;
          const info = gl.getExtension("WEBGL_debug_renderer_info");
          const name = String(gl.getParameter(info ? info.UNMASKED_RENDERER_WEBGL : gl.RENDERER));
          gl.getExtension("WEBGL_lose_context")?.loseContext();
          return name;
        }"""
    )


def expected_core(renderer: str | None) -> str:
    """Hosted runners have no GPU, where the view must keep the still core."""
    software = ("swiftshader", "basic render", "llvmpipe", "softpipe", "software")
    if not renderer or any(name in renderer.lower() for name in software):
        return "static"
    return "realtime"


def run_voice_model(browser: Browser, out: Path, checks: Checks) -> None:
    """The model chosen in Settings must also answer speech, and the label must follow the host."""
    route = "openrouter/deepseek/deepseek-v4-flash"
    asked = "() => window.__host.calls.filter(([c]) => ['handsfree','mute'].includes(c))"
    for size in [(380, 540), (442, 640)]:
        page = open_view(
            browser,
            size,
            {"route": route, "startup": False},
            initial={"keys": {"openrouter": True}},
        )
        page.on("pageerror", lambda _: checks.check("no voice model script error", False))
        page.wait_for_timeout(450)
        page.locator(".wakeCard").click()
        set_host(page, {"voice": ["wake", 1, "", "", False, 9, "", True, ""]})
        checks.check(
            f"{size} an older choice keeps speech local and says so",
            page.evaluate(asked) == [["handsfree", {}]]
            and "Local" in page.locator(".model").inner_text()
            and "Voice uses local Qwen" in page.locator(".handsfree").inner_text(),
        )
        page.get_by_label("Settings", exact=True).click()
        page.get_by_label("Hosted voice").click()
        page.wait_for_timeout(300)
        checks.check(
            f"{size} switching mutes the running session first",
            [c for c, _ in page.evaluate(asked)] == ["handsfree", "mute"],
        )
        set_host(page, {})
        page.wait_for_function(f"({asked})().length === 3", timeout=10000)
        checks.check(
            f"{size} hands-free restarts with the chosen model",
            page.evaluate(asked)[-1] == ["handsfree", {"route": route}],
        )
        set_host(page, {"voice": ["wake", 2, "", "", False, 9, "", True, route]})
        checks.check(
            f"{size} label names the model answering speech",
            "OpenRouter" in page.locator(".model").inner_text() and fits(page)[0],
        )
        page.screenshot(path=out / f"{size[0]}x{size[1]}-voice-model.png")
        set_host(page, {"voice": ["looking", 2, "", "", False, None, "", True, route]})
        checks.check(
            f"{size} screen questions stay local", "Local" in page.locator(".model").inner_text()
        )
        page.get_by_label("Settings", exact=True).click()
        page.get_by_role("button", name="Local Open weights").click()
        page.get_by_role("button", name="Use local Qwen").click()
        set_host(page, {})
        page.wait_for_function(f"({asked})().length === 5", timeout=10000)
        checks.check(
            f"{size} choosing local returns speech to this PC",
            page.evaluate(asked)[-1] == ["handsfree", {}],
        )
        set_host(page, {"snapshot": ["stopped", 0, ""]})
        page.wait_for_timeout(450)
        checks.check(
            f"{size} nothing restarts after an emergency stop", len(page.evaluate(asked)) == 5
        )
        page.close()


def run_behaviour(browser: Browser, out: Path, checks: Checks) -> None:
    page = open_view(
        browser, (442, 640), {"quality": "performance", "startup": False, "motion": "system"}
    )
    page.wait_for_timeout(1200)
    renderer = renderer_name(page)
    expected = expected_core(renderer)
    if expected == "static":
        print("NOTE  no hardware WebGL here, so the real-time core is not exercised")
    mode = page.locator(".core").get_attribute("data-mode")
    checks.check("core matches the graphics hardware", mode == expected, f"{mode}, {renderer}")

    checks.check(
        "first input is the question box",
        page.evaluate("document.querySelector('input').getAttribute('aria-label')") == "Ask JARVIS",
    )
    page.fill("input[aria-label='Ask JARVIS']", QUESTION)
    page.click("text=Review ↗")
    calls = page.evaluate("window.__host.calls.filter(c => c[0] === 'propose')")
    checks.check(
        "Review proposes the exact text", calls == [["propose", {"question": QUESTION}]], str(calls)
    )

    set_host(page, {"snapshot": ["review", 9, QUESTION]})
    approve = page.locator("button", has_text="Approve once")
    early = approve.is_disabled()
    page.wait_for_timeout(800)
    checks.check(
        "Approve once is disabled before 700 ms and enabled after", early and approve.is_enabled()
    )
    names = page.evaluate("[...document.querySelectorAll('button')].map(b => b.textContent)")
    checks.check(
        "native test labels unchanged", "Deny" in names and "Approve once" in names, str(names)
    )

    set_host(page, {"task": ["running", 2, STEPS, 2, ""]})
    step = page.locator("button", has_text="Approve step 2")
    early = step.is_disabled()
    page.wait_for_timeout(800)
    checks.check(
        "Approve step is disabled before 700 ms and enabled after", early and step.is_enabled()
    )
    words = page.locator(".task li .word").all_inner_texts()
    checks.check(
        "steps carry words, not only colour",
        words == ["COMPLETED", "AWAITING APPROVAL", "PLANNED"],
        str(words),
    )

    set_host(page, {})
    page.keyboard.press("Escape")
    page.wait_for_timeout(100)
    checks.check(
        "Escape dismisses to the tray",
        page.evaluate("window.__host.calls.some(c => c[0] === 'dismiss')"),
    )

    page.evaluate("document.activeElement.blur()")
    seen: list[str] = []
    for _ in range(14):
        page.keyboard.press("Tab")
        seen.append(
            page.evaluate(
                "(document.activeElement.getAttribute('aria-label') || document.activeElement.textContent || '').trim()"
            )
        )
    checks.check(
        "keyboard reaches the question box, Talk and Emergency stop",
        {"Ask JARVIS", "🎙 Talk", "■   Emergency stop"} <= {s.replace("\xa0", " ") for s in seen},
        str(seen),
    )
    ring = page.evaluate("getComputedStyle(document.activeElement).boxShadow")
    checks.check("focused control shows a focus ring", ring not in ("", "none"), ring)

    page.click("button[aria-label='Settings']")
    page.wait_for_timeout(400)
    checks.check("settings opens as a dialog", page.locator("[role=dialog]").count() == 1)
    page.screenshot(path=out / "442x640-settings.png")
    page.click("text=Cinematic")
    stored = page.evaluate("JSON.parse(localStorage.getItem('jarvis.view.v1')).quality")
    checks.check("quality choice is stored", stored == "cinematic", str(stored))
    page.keyboard.press("Escape")
    page.wait_for_selector("[role=dialog]", state="detached", timeout=3000)
    dialogs = page.locator("[role=dialog]").count()
    dismissals = page.evaluate("window.__host.calls.filter(c => c[0] === 'dismiss').length")
    checks.check(
        "Escape closes settings without dismissing",
        dialogs == 0 and dismissals == 1,
        f"{dialogs} dialogs, {dismissals} dismissals",
    )
    page.wait_for_timeout(1000)
    page.screenshot(path=out / "442x640-idle-cinematic.png")
    checks.check(
        "cinematic core matches the graphics hardware",
        page.locator(".core").get_attribute("data-mode") == expected,
        expected,
    )

    page.click("text=Guide")
    page.wait_for_timeout(400)
    page.screenshot(path=out / "442x640-guide.png")
    checks.check("guide keeps its anchors", page.locator("main[data-guide=header]").count() == 1)
    page.close()


def startup_text(page: Page, expected: str) -> str:
    """Waits for the text and reads it in one step, since the overlay closes by itself."""
    try:
        return page.wait_for_function(
            """expected => {
              const text = document.querySelector(".startup .checks")?.innerText ?? "";
              return text.includes(expected) && text;
            }""",
            arg=expected,
            timeout=10000,
        ).json_value()
    except PlaywrightTimeout:
        return ""


def startup_gone(page: Page) -> bool:
    try:
        page.wait_for_selector(".startup", state="detached", timeout=10000)
    except PlaywrightTimeout:
        return False
    return True


def run_startup(browser: Browser, out: Path, checks: Checks) -> None:
    page = open_view(
        browser, (442, 640), {"quality": "performance", "startup": True, "motion": "system"}
    )
    checks.check("startup shows", page.locator(".startup").count() == 1)
    checks.check(
        "controls exist under the startup overlay", page.locator("form input").count() == 1
    )
    text = startup_text(page, "Connected")
    page.wait_for_timeout(700)
    page.screenshot(path=out / "442x640-startup-early.png")
    page.wait_for_timeout(700)
    page.screenshot(path=out / "442x640-startup-checks.png")
    checks.check(
        "startup reports the real host answer", "Connected" in text, text.replace("\n", " ")
    )
    checks.check("startup ends by itself without a fixed wait", startup_gone(page))
    page.close()

    page = open_view(
        browser,
        (442, 640),
        {"quality": "performance", "startup": True, "motion": "system"},
        initial={"fail": True},
    )
    text = startup_text(page, "Unavailable")
    checks.check(
        "startup shows an unreachable host as unavailable",
        "Unavailable" in text,
        text.replace("\n", " "),
    )
    checks.check(
        "startup claims nothing it could not check",
        bool(text) and "Clear" not in text and "Ready" not in text,
    )
    startup_gone(page)
    checks.check(
        "no success shown while disconnected", status(page) == "disconnected", status(page)
    )
    page.close()

    # An unanswered host holds startup open, so only the key can close it.
    page = open_view(
        browser,
        (442, 640),
        {"quality": "performance", "startup": True, "motion": "system"},
        initial={"hang": True},
    )
    page.wait_for_timeout(3000)
    held = page.locator(".startup").count() == 1
    page.keyboard.press("x")
    checks.check("any key skips startup", held and startup_gone(page), f"held {held}")
    page.close()


def run_fallbacks(pw: Any, browser: Browser, out: Path, checks: Checks) -> None:
    page = open_view(
        browser,
        (442, 640),
        {"quality": "balanced", "startup": True, "motion": "system"},
        reduced=True,
    )
    page.wait_for_timeout(600)
    checks.check("Windows reduced motion skips startup", page.locator(".startup").count() == 0)
    checks.check(
        "Windows reduced motion uses the still core",
        page.locator(".core").get_attribute("data-mode") == "static",
    )
    page.close()

    page = open_view(
        browser, (442, 640), {"quality": "balanced", "startup": False, "motion": "reduce"}
    )
    page.wait_for_timeout(600)
    checks.check(
        "reduce-motion setting uses the still core",
        page.locator(".core").get_attribute("data-mode") == "static",
    )
    page.close()

    nogl = pw.chromium.launch(
        channel="msedge", headless=True, args=["--disable-webgl", "--disable-3d-apis"]
    )
    page = open_view(
        nogl, (442, 640), {"quality": "cinematic", "startup": False, "motion": "system"}
    )
    page.wait_for_timeout(800)
    checks.check(
        "without WebGL the still core is shown",
        page.locator(".core").get_attribute("data-mode") == "static"
        and page.locator(".coreFallback").count() == 1,
    )
    page.screenshot(path=out / "442x640-no-webgl.png")
    page.close()
    nogl.close()

    software = pw.chromium.launch(
        channel="msedge",
        headless=True,
        args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"],
    )
    page = open_view(
        software, (442, 640), {"quality": "cinematic", "startup": False, "motion": "system"}
    )
    page.wait_for_timeout(800)
    renderer = renderer_name(page)
    checks.check(
        "software WebGL uses the still core",
        "swiftshader" in (renderer or "").lower()
        and page.locator(".core").get_attribute("data-mode") == "static"
        and page.locator(".coreFallback").count() == 1,
        str(renderer),
    )
    page.close()
    software.close()


def sample(
    browser: Browser, quality: str, state: dict[str, Any], seconds: float
) -> tuple[float, float]:
    """Main-thread busy percentage of one core and used JS heap in MiB, for one fresh page."""
    page = open_view(
        browser, (442, 640), {"quality": quality, "startup": False, "motion": "system"}
    )
    set_host(page, state)
    page.wait_for_timeout(1500)
    cdp = page.context.new_cdp_session(page)
    cdp.send("Performance.enable")

    def metric(name: str) -> float:
        return next(
            m["value"] for m in cdp.send("Performance.getMetrics")["metrics"] if m["name"] == name
        )

    start_task, start = metric("TaskDuration"), time.perf_counter()
    page.wait_for_timeout(seconds * 1000)
    busy = (metric("TaskDuration") - start_task) / (time.perf_counter() - start) * 100
    heap = metric("JSHeapUsedSize") / 2**20
    page.close()
    return busy, heap


def measure(browser: Browser, seconds: float, repeat: int, qualities: list[str]) -> None:
    """Median and range over fresh pages, per quality, idle and while thinking."""
    for quality in qualities:
        for state_name, state in [
            ("idle", {}),
            ("thinking", {"snapshot": ["running", 1, QUESTION]}),
        ]:
            runs = [sample(browser, quality, state, seconds) for _ in range(repeat)]
            busy = sorted(r[0] for r in runs)
            heap = statistics.median(r[1] for r in runs)
            print(
                f"MEASURE  {quality:<11} {state_name:<8} main thread median {statistics.median(busy):4.1f} %"
                f" (range {busy[0]:.1f}–{busy[-1]:.1f}) of one core · heap {heap:4.1f} MiB · {repeat} runs"
            )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, required=True, help="folder for screenshots")
    parser.add_argument(
        "--measure", type=float, default=0, help="seconds per measurement, 0 to skip"
    )
    parser.add_argument("--repeat", type=int, default=5, help="fresh pages per measurement")
    parser.add_argument(
        "--qualities", default="performance,balanced,cinematic", help="comma-separated"
    )
    parser.add_argument("--measure-only", action="store_true", help="skip the checks")
    parser.add_argument("--dist", type=Path, default=DIST, help="built view to serve")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    _served[0] = args.dist.resolve()
    if not (_served[0] / "index.html").is_file():
        print("Build the view first: npm run build in apps/desktop")
        return 2
    args.out.mkdir(parents=True, exist_ok=True)
    checks = Checks()
    steps: list[Callable[..., None]] = [
        run_models,
        run_voice_model,
        run_states,
        run_behaviour,
        run_startup,
    ]
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge", headless=True)
        if not args.measure_only:
            for step in steps:
                step(browser, args.out, checks)
            run_fallbacks(pw, browser, args.out, checks)
        if args.measure:
            measure(browser, args.measure, args.repeat, args.qualities.split(","))
        browser.close()
    print(f"{'FAILED' if checks.failed else 'PASSED'} with {checks.failed} failing checks")
    return 1 if checks.failed else 0


if __name__ == "__main__":
    sys.exit(main())
