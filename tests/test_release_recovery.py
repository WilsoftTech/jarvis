"""Phase 29 offline tests. No hardware, model, installer or speech service."""

from array import array

import pytest

from scripts import check_payload, release_probe, review_release


def test_installed_control_loss_probe(tmp_path, monkeypatch):
    original = release_probe.pipe.serve

    async def isolated(source, sink, **kwargs):
        await original(source, sink, flag=tmp_path / "stop", **kwargs)

    monkeypatch.setattr(release_probe.pipe, "serve", isolated)
    release_probe.control_loss()


@pytest.mark.parametrize("extra", [b"", b"question private\n"])
def test_control_loss_probe_rejects_success_or_pending_draft(monkeypatch, extra):
    async def invalid(source, sink, **kwargs):
        sink.write(b"stage opening\nstage wake\n" + extra)
        if extra:
            raise release_probe.asyncio.CancelledError

    monkeypatch.setattr(release_probe.pipe, "serve", invalid)
    with pytest.raises(RuntimeError, match="Control loss") as error:
        release_probe.control_loss()
    assert "private" not in str(error.value)


def test_candidate_uses_previous_installer_and_requires_recovery(monkeypatch):
    pins = review_release.candidate_pins("1.1.2")
    old = review_release.candidate_pins("1.1.1")
    assert pins["artifacts"]["1.1.1"] == old["artifacts"]["1.1.1"]
    assert pins["checks"].count("installed recovery fixture") == 1
    assert len(pins["checks"]) == 63
    monkeypatch.setattr(review_release, "preflight", lambda *_: None)
    monkeypatch.setattr(check_payload, "check_payload", lambda path, version, digest: version)
    assert check_payload.staged("1.1.2") == ["1.1.1", "1.1.2"]
    with pytest.raises(ValueError):
        review_release.candidate_pins("../private")
    with pytest.raises(SystemExit):
        check_payload.main(["--payload", ".", "--candidate", "1.1.2"])


def test_quiet_input_passes_endpoint_with_complete_frames():
    voice = release_probe.whisper
    pcm = array("h", [5000, -5000] * (voice.CHUNK * 2)).tobytes()
    blocks = release_probe.quiet_chunks(pcm)
    assert max(level for level, _ in blocks) == 240
    assert all(len(block) == voice.CHUNK * 2 for _, block in blocks)
    assert voice.endpoint(iter(blocks), release_probe.threading.Event())
    with pytest.raises(ValueError):
        release_probe.quiet_chunks(bytes(100))


@pytest.mark.parametrize("failure", ["disconnect", "reply", "extra", "missing", None])
def test_recovery_requires_one_reviewable_draft(monkeypatch, failure):
    calls = []

    async def listen(chunks):
        calls.append(bool(chunks))
        if not chunks:
            return [
                b"stage opening",
                b"stage wake",
                b"notice Microphone input stopped. Check the connection and press Talk again.",
            ] + ([b"question private"] if failure == "disconnect" else [])
        events = [b"stage opening", b"stage wake", b"stage transcribing"]
        if failure == "missing":
            return []
        if failure == "extra":
            events.append(b"notice private")
        kind = b"reply" if failure == "reply" else b"question"
        return events + [kind + b" private days in a week?"]

    monkeypatch.setattr(release_probe, "synthetic_listen", listen)
    monkeypatch.setattr(release_probe.subprocess, "check_output", lambda *a, **kw: b"xx")
    if failure:
        with pytest.raises(RuntimeError) as error:
            release_probe.recovery()
        assert "private" not in str(error.value)
    else:
        release_probe.recovery()
    assert calls == ([False] if failure == "disconnect" else [False, True])
