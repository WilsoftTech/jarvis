"""In-memory HTTPS origins in a disposable, offline Edge context."""

import logging
import os
from collections.abc import Callable
from threading import Event

from playwright.sync_api import Page, Route, sync_playwright

from ..control.gate import Denied
from .policy import FORM, RECEIPT, BrowserGate, Proposal, Step

_HTML = f"""<!doctype html><title>Practice</title>
<form method="post" action="{RECEIPT}">
<label>Note <input name="note" maxlength="48"></label>
<button type="submit">Submit</button></form>"""
_DONE = "<!doctype html><title>Receipt</title><h1>Practice received</h1>"


def _validate(page: Page, note: str) -> None:
    form = page.locator("form")
    if (
        page.url != FORM
        or len(page.context.pages) != 1
        or len(page.frames) != 1
        or form.count() != 1
        or form.get_attribute("action") != RECEIPT
        or form.get_attribute("method") != "post"
        or form.locator("input").count() != 1
        or form.locator('input[name="note"]').input_value() != note
        or form.locator('button[type="submit"]').count() != 1
    ):
        raise Denied


def run(note: str, stopped: Event, confirm: Callable[[Proposal], bool]) -> None:
    gate = BrowserGate(note, stopped)
    opening = gate.authorize(Step.OPEN, confirm)
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper()
        in {
            "SYSTEMROOT",
            "WINDIR",
            "TEMP",
            "TMP",
            "LOCALAPPDATA",
            "PROGRAMFILES",
            "PROGRAMFILES(X86)",
            "USERPROFILE",
            "APPDATA",
        }
    }
    with sync_playwright() as engine:
        gate.check()
        browser = engine.chromium.launch(
            channel="msedge",
            headless=True,
            chromium_sandbox=True,
            env=env,
            timeout=12000,
            args=["--disable-background-networking", "--disable-sync"],
        )
        try:
            context = browser.new_context(
                offline=True,
                accept_downloads=False,
                service_workers="block",
                java_script_enabled=False,
            )
            context.set_default_timeout(4000)
            page = context.new_page()

            def intercept(route: Route) -> None:
                req = route.request
                try:
                    if (
                        not req.is_navigation_request()
                        or req.frame != page.main_frame
                        or req.redirected_from
                    ):
                        raise Denied
                    step = gate.admit(req.method, req.url, req.post_data_buffer)
                    gate.check()
                except Denied:
                    logging.getLogger("jarvis").info("browser_request_blocked")
                    stopped.set()
                    route.abort("blockedbyclient")
                    return
                route.fulfill(
                    status=200,
                    content_type="text/html",
                    body=_HTML if step is Step.OPEN else _DONE,
                    headers={
                        "Cache-Control": "no-store",
                        "Content-Security-Policy": "default-src 'none'; base-uri 'none'; form-action https://receipt.invalid/submit",
                    },
                )

            context.route("**/*", intercept)
            gate.check()
            page.goto(FORM)
            _validate(page, "")
            gate.verified(opening)

            fill = gate.authorize(Step.FILL, confirm)
            _validate(page, "")
            gate.check()
            page.get_by_label("Note", exact=True).fill(fill.note)
            _validate(page, fill.note)
            gate.verified(fill)

            submit = gate.authorize(Step.SUBMIT, confirm)
            _validate(page, submit.note)
            gate.check()
            page.get_by_role("button", name="Submit", exact=True).click()
            page.wait_for_url(RECEIPT)
            if page.url != RECEIPT or page.locator("h1").inner_text() != "Practice received":
                raise Denied
            gate.verified(submit)
        finally:
            browser.close()
