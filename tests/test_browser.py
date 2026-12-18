from threading import Event

import pytest

from apps.backend.browser.policy import FORM, RECEIPT, BrowserGate, Step
from apps.backend.control.gate import Denied


def yes(_):
    return True


def filled(stopped=None, clock=lambda: 0):
    gate = BrowserGate("Synthetic note", stopped or Event(), clock)
    review = gate.authorize(Step.OPEN, yes)
    assert gate.admit("GET", FORM, None) is Step.OPEN
    gate.verified(review)
    gate.verified(gate.authorize(Step.FILL, yes))
    return gate


@pytest.mark.parametrize("note", ["", "   ", "a\nb", "a&b", "x" * 49, None])
def test_invalid_note_rejected_before_browser_access(note):
    with pytest.raises(ValueError):
        BrowserGate(note, Event())


@pytest.mark.parametrize("reply", [False, 1, "yes", None])
def test_external_post_denied_without_explicit_approval(reply):
    gate = filled()
    with pytest.raises(Denied):
        gate.authorize(Step.SUBMIT, lambda _: reply)
    with pytest.raises(Denied):
        gate.admit("POST", RECEIPT, b"note=Synthetic+note")


def test_one_shot_post_bound_to_review_and_session():
    gate = filled()
    other = filled()
    review = gate.authorize(Step.SUBMIT, yes)
    assert review.url == RECEIPT and review.note == "Synthetic note"
    assert "Synthetic note" not in repr(review)
    with pytest.raises(Denied):
        other.verified(review)
    assert gate.admit("POST", RECEIPT, b"note=Synthetic+note") == Step.SUBMIT
    gate.verified(review)
    with pytest.raises(Denied):
        gate.admit("POST", RECEIPT, b"note=Synthetic+note")


@pytest.mark.parametrize(
    "method,url,body",
    [
        ("GET", RECEIPT, None),
        ("POST", RECEIPT, b"note=changed"),
        ("POST", RECEIPT, b"note=Synthetic+note&extra=x"),
        ("POST", RECEIPT + "?extra=x", b"note=Synthetic+note"),
        ("POST", "https://receipt.invalid.evil.invalid/submit", b"note=Synthetic+note"),
        ("POST", "http://receipt.invalid/submit", b"note=Synthetic+note"),
        ("POST", "https://receipt.invalid:8443/submit", b"note=Synthetic+note"),
        ("GET", "file:///fixture", None),
    ],
)
def test_mismatched_request_revokes_session(method, url, body):
    gate = filled()
    gate.authorize(Step.SUBMIT, yes)
    with pytest.raises(Denied):
        gate.admit(method, url, body)
    with pytest.raises(Denied):
        gate.admit("POST", RECEIPT, b"note=Synthetic+note")


def test_no_skipping_or_unobserved_success():
    gate = BrowserGate("Practice", Event())
    with pytest.raises(Denied):
        gate.authorize(Step.SUBMIT, yes)
    opening = gate.authorize(Step.OPEN, yes)
    with pytest.raises(Denied):
        gate.verified(opening)
    with pytest.raises(Denied):
        gate.authorize(Step.FILL, yes)


@pytest.mark.parametrize("failure", ["late", "stopped", "deadline"])
def test_dispatch_rechecks_expiry_and_stop(failure):
    now = 0
    stop = Event()
    gate = filled(stop, lambda: now)
    if failure == "deadline":
        now = 85
    gate.authorize(Step.SUBMIT, yes)
    if failure == "stopped":
        stop.set()
    else:
        now = 90 if failure == "deadline" else 30
    with pytest.raises(Denied):
        gate.admit("POST", RECEIPT, b"note=Synthetic+note")


def test_cancel_pending_review():
    gate = filled()

    def cancel(_):
        gate.cancel()
        return True

    with pytest.raises(Denied):
        gate.authorize(Step.SUBMIT, cancel)


def test_cancel_after_review_before_post():
    gate = filled()
    gate.authorize(Step.SUBMIT, yes)
    gate.cancel()
    with pytest.raises(Denied):
        gate.admit("POST", RECEIPT, b"note=Synthetic+note")
