import pytest

from apps.backend import emergency
from apps.backend.core.config import Settings


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch):
    monkeypatch.delenv("JARVIS_API_TOKEN", raising=False)
    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)


@pytest.fixture(autouse=True)
def no_registered_apps(monkeypatch):
    """Voice tests never read the checkout's data/apps.json. Tests opt in to a registry."""
    try:
        from apps.backend.voice import pipe
    except ImportError:
        return
    monkeypatch.setattr(pipe, "load_registry", lambda *args: {})


@pytest.fixture(autouse=True)
def emergency_flag(monkeypatch, tmp_path_factory):
    """Each test gets its own shared stop, never the checkout's data/emergency.stop."""
    flag = tmp_path_factory.mktemp("emergency") / "emergency.stop"
    monkeypatch.setattr(emergency, "DEFAULT_FLAG", flag)
    return flag
