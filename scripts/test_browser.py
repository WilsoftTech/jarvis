"""Opt-in isolated Edge fixture. No external HTTP server or user profile."""

from threading import Event
from unittest.mock import patch

from playwright.sync_api import Error

from apps.backend.browser import workflow
from apps.backend.browser.policy import BrowserGate, Step
from apps.backend.control.gate import Denied


def main() -> None:
    seen = []
    original = BrowserGate.admit

    def record(gate, method, url, body):
        seen.append((method, url))
        return original(gate, method, url, body)

    with patch.object(BrowserGate, "admit", record):
        workflow.run("Synthetic note", Event(), lambda _: True)
        if seen != [("GET", workflow.FORM), ("POST", workflow.RECEIPT)]:
            raise AssertionError("Unexpected form traffic")
        print("Isolated GET, fill, cross-origin POST and receipt verified")
        seen.clear()
        try:
            workflow.run("Synthetic note", Event(), lambda p: p.step is not Step.SUBMIT)
        except Denied:
            if seen != [("GET", workflow.FORM)]:
                raise AssertionError("Unexpected submission") from None
        else:
            raise AssertionError("Decline ignored")
        print("Declined submission produced no POST")
        seen.clear()
        stopped = Event()
        destination = "https://unauthorized.invalid/redirect"
        html = f'<meta http-equiv="refresh" content="0;url={destination}">' + workflow._HTML
        validate = workflow._validate

        def wait_for_redirect(page, note):
            page.wait_for_timeout(500)
            validate(page, note)

        with (
            patch.object(workflow, "_HTML", html),
            patch.object(workflow, "_validate", wait_for_redirect),
        ):
            try:
                workflow.run("Synthetic note", stopped, lambda p: p.step is Step.OPEN)
            except (Denied, Error):
                if not stopped.is_set() or seen != [("GET", workflow.FORM), ("GET", destination)]:
                    raise AssertionError("Redirect interception unverified") from None
            else:
                raise AssertionError("Redirect accepted")
        print("Unapproved meta redirect intercepted and refused")


if __name__ == "__main__":
    main()
