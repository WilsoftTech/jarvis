import asyncio
import errno
import io
import json
import logging
import socket
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pytest

pytest.importorskip("fastapi", reason="Optional backend extra is absent")
import httpx
import uvicorn

from apps.backend.core.config import Settings
from apps.backend.core.logging import configure_logging
from apps.backend.main import create_app, main
from apps.backend.version import VERSION


@pytest.fixture(autouse=True)
def restore_logging():
    names = ("jarvis", "uvicorn", "uvicorn.error", "uvicorn.access", "uvicorn.asgi")
    saved = {log: (log.handlers, log.level, log.propagate) for log in map(logging.getLogger, names)}
    try:
        yield
    finally:
        for logger, (handlers, level, propagate) in saved.items():
            logger.handlers = handlers
            logger.setLevel(level)
            logger.propagate = propagate


@pytest.mark.parametrize("name", ["jarvis", "uvicorn.error"])
@pytest.mark.parametrize("permanent", [True, False])
def test_failed_log_write_keeps_record_private(name, permanent):
    class BrokenStream(io.StringIO):
        failed = False

        def write(self, value):
            if permanent or not self.failed:
                self.failed = True
                raise OSError("SYNTHETIC_FAILURE")
            return super().write(value)

    with patch("sys.stderr", BrokenStream()) as stream:
        configure_logging("INFO")
        logger = logging.getLogger(name)
        logger.error("RAW %s", "SECRET")
        assert stream.failed and not stream.getvalue()
        logger.error("request_failed")
        if not permanent:
            assert json.loads(stream.getvalue())["level"] == "ERROR"


def test_sanitized_diagnostics(capsys):
    configure_logging("DEBUG")
    configure_logging("DEBUG")
    server = logging.getLogger("uvicorn.error")
    server.error(OSError(errno.EADDRINUSE, "PRIVATE_MARKER"))
    server.error("Application startup failed. Exiting.")
    server.error(OSError(errno.EIO, "PRIVATE_MARKER"))
    logger = logging.getLogger("jarvis")
    logger.warning("PRIVATE_MARKER")
    try:
        raise RuntimeError("PRIVATE_MARKER")
    except RuntimeError:
        logger.exception("request_failed", extra={"prompt": "PRIVATE_MARKER"})
    output = capsys.readouterr().err
    assert "PRIVATE_MARKER" not in output
    events = [json.loads(line) for line in output.splitlines()]
    assert all(set(item) == {"time", "level", "event"} for item in events)
    assert events[3]["level"] == "WARNING"
    assert [item["event"] for item in events] == [
        "server_bind_failed",
        "server_startup_failed",
        "server_error",
        "server_event",
        "request_failed",
    ]


def test_reject_before_binding():
    with TemporaryDirectory() as folder, patch("apps.backend.main.uvicorn.run") as serve:
        path = Path(folder) / ".env"
        path.write_text("APP_HOST=0.0.0.0", encoding="utf-8")
        with pytest.raises(SystemExit, match="APP_HOST"):
            main(path)
        serve.assert_not_called()


def test_real_server_failures(capsys):
    configure_logging("INFO")
    app = create_app(Settings(_env_file=None))
    with socket.socket() as occupied:
        occupied.bind(("127.0.0.1", 0))
        occupied.listen()
        port = occupied.getsockname()[1]
        with pytest.raises(SystemExit):
            uvicorn.run(app, host="127.0.0.1", port=port, log_config=None, ws="none")
    bind = capsys.readouterr().err
    assert "server_bind_failed" in bind and "server_started" not in bind

    @asynccontextmanager
    async def failed_startup(app):
        raise RuntimeError("PRIVATE_MARKER")
        yield

    app.router.lifespan_context = failed_startup
    with pytest.raises(SystemExit):
        uvicorn.run(app, host="127.0.0.1", port=0, log_config=None, ws="none", lifespan="on")
    failure = capsys.readouterr().err
    assert "server_startup_failed" in failure and "PRIVATE_MARKER" not in failure
    assert "server_bind_failed" not in failure


async def exercise(server):
    task = asyncio.create_task(server.serve())
    try:
        async with asyncio.timeout(10):
            while not server.started:
                if task.done():
                    await task
                    pytest.fail("Server exited before listening")
                await asyncio.sleep(0.01)
        host, port = server.servers[0].sockets[0].getsockname()
        assert host == "127.0.0.1"
        async with httpx.AsyncClient(base_url=f"http://{host}:{port}", trust_env=False) as client:
            for method, path, code in (
                ("GET", "/api/v1/status", 200),
                ("POST", "/health", 405),
                ("GET", "/docs", 404),
                ("GET", "/openapi.json", 404),
                ("POST", "/api/v1/run", 404),
            ):
                response = await client.request(method, path, content="PRIVATE_MARKER")
                assert response.status_code == code
                assert "PRIVATE_MARKER" not in response.text
                if code == 200:
                    assert response.json() == {
                        "name": "JARVIS",
                        "version": VERSION,
                        "environment": "test",
                        "phase": 2,
                        "status": "running",
                    }
            batch = await asyncio.gather(
                *(client.get("/health?q=PRIVATE_MARKER") for _ in range(24))
            )
            for response in batch:
                assert response.status_code == 200
                assert response.json() == {
                    "status": "healthy",
                    "service": "jarvis",
                    "version": VERSION,
                }
    finally:
        server.should_exit = True
        await asyncio.wait_for(task, timeout=10)
    assert all(not listener.is_serving() for listener in server.servers)


def test_live_loopback(monkeypatch, capsys):
    monkeypatch.setenv("AUDIT_PRIVATE", "PRIVATE_MARKER")

    def run(app, **kwargs):
        # Keep launcher configuration. Port zero lets Windows reserve an available port.
        kwargs["port"] = 0
        asyncio.run(exercise(uvicorn.Server(uvicorn.Config(app, **kwargs))))

    with TemporaryDirectory() as folder, patch("apps.backend.main.uvicorn.run", run):
        path = Path(folder) / ".env"
        path.write_text("APP_ENV=test", encoding="utf-8")
        main(path)
    out, err = capsys.readouterr()
    assert "PRIVATE_MARKER" not in out + err
    events = [json.loads(line)["event"] for line in err.splitlines()]
    assert [event for event in events if event != "server_event"] == [
        "server_starting",
        "application_startup",
        "server_started",
        "server_stopping",
        "application_shutdown",
        "server_stopped",
    ]
