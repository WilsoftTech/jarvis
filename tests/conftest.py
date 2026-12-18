import pytest

from apps.backend import emergency
from apps.backend.core.config import Settings


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch):
    monkeypatch.delenv("JARVIS_API_TOKEN", raising=False)
    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)


@pytest.fixture(autouse=True)
def emergency_flag(monkeypatch, tmp_path_factory):
    """Each test gets its own shared stop, never the checkout's data/emergency.stop."""
    flag = tmp_path_factory.mktemp("emergency") / "emergency.stop"
    monkeypatch.setattr(emergency, "DEFAULT_FLAG", flag)
    return flag
