import asyncio
import logging

import pytest

pytest.importorskip("fastapi", reason="Optional backend extra is absent")
import httpx

from apps.backend.core.config import Settings
from apps.backend.main import create_app
from apps.backend.version import VERSION


@pytest.fixture
def app():
    return create_app(Settings(_env_file=None))


def get(app, path):
    async def request():
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://localhost") as client:
            return await client.get(path)

    return asyncio.run(request())


def test_initialization_and_lifecycle(app, caplog):
    assert app.title == "JARVIS"
    assert app.version == VERSION
    assert not hasattr(app.state, "settings")

    async def cycle():
        async with app.router.lifespan_context(app):
            assert caplog.messages == ["application_startup"]

    with caplog.at_level(logging.INFO, logger="jarvis"):
        asyncio.run(cycle())
    assert caplog.messages == ["application_startup", "application_shutdown"]


def test_health(app):
    response = get(app, "/health")
    assert response.status_code == 200
    assert response.json() == {"status": "healthy", "service": "jarvis", "version": VERSION}


def test_public_contract(monkeypatch):
    monkeypatch.setenv("PRIVATE_TOKEN", "secret-marker")
    settings = Settings(
        _env_file=None,
        app_env="test",
        app_name="Lab",
        app_version="1.2.3",
        app_port=54321,
        log_level="CRITICAL",
    )
    app = create_app(settings)
    response = get(app, "/api/v1/status")
    assert response.status_code == 200
    assert response.json() == {
        "name": "Lab",
        "version": "1.2.3",
        "environment": "test",
        "phase": 2,
        "status": "running",
    }
    health = get(app, "/health")
    assert health.json()["version"] == "1.2.3"
    for private in ("secret-marker", "54321", "CRITICAL", "127.0.0.1"):
        assert private not in response.text + health.text
    assert get(app, "/status").status_code == 404


def test_unexpected_errors_are_redacted(app, caplog):
    @app.get("/failure")
    async def failure():
        raise RuntimeError("private-marker")

    response = get(app, "/failure")
    assert response.status_code == 500
    assert response.json() == {"detail": "Internal server error"}
    assert "private-marker" not in caplog.text
