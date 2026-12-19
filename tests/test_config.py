from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from pydantic import ValidationError

from apps.backend.core.config import Settings, load_settings
from apps.backend.version import VERSION


@pytest.fixture
def config_file():
    with TemporaryDirectory() as folder:
        yield Path(folder) / ".env"


def test_defaults_and_absent_file(config_file):
    defaults = Settings(_env_file=None)
    assert defaults == Settings(_env_file=config_file)
    assert defaults.model_dump() == {
        "app_name": "JARVIS",
        "app_version": VERSION,
        "app_env": "development",
        "app_host": "127.0.0.1",
        "app_port": 8765,
        "log_level": "INFO",
    }


def test_file_and_environment_precedence(monkeypatch, config_file):
    path = config_file
    path.write_text(
        "# test\n export APP_NAME = 'Lab #2'  # public\nAPP_ENV=\"test\"\n"
        "APP_PORT = 9182 # local\nAPP_VERSION=4.3.2\nLOG_LEVEL=DEBUG\n",
        encoding="utf-8-sig",
    )
    file = Settings(_env_file=path)
    assert (file.app_name, file.app_env, file.app_version) == ("Lab #2", "test", "4.3.2")
    assert (file.app_port, file.log_level) == (9182, "DEBUG")
    monkeypatch.setenv("APP_PORT", "1")
    assert Settings(_env_file=path).app_port == 1
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("APP_HOST", "::1")
    monkeypatch.setenv("LOG_LEVEL", "WARNING")
    monkeypatch.setenv("APP_PORT", "65535")
    settings = Settings(_env_file=path)
    assert settings.app_env == "production"
    assert settings.app_port == 65535
    assert settings.log_level == "WARNING"
    assert settings.app_host == "::1"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("APP_ENV", "unknown"),
        ("APP_PORT", "0"),
        ("APP_PORT", "65536"),
        ("APP_PORT", "abc"),
        ("APP_PORT", "1.5"),
        ("LOG_LEVEL", "TRACE"),
        ("APP_HOST", "0.0.0.0"),
        ("APP_HOST", "192.168.1.1"),
        ("APP_NAME", "  "),
        ("APP_VERSION", "latest"),
    ],
)
def test_invalid_environment(monkeypatch, field, value):
    monkeypatch.setenv(field, value)
    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None)
    assert error.value.errors()[0]["loc"] == (field.lower(),)


def test_invalid_startup_hides_value(monkeypatch, config_file):
    monkeypatch.setenv("APP_PORT", "private-marker")
    with pytest.raises(SystemExit, match="APP_PORT") as error:
        load_settings(config_file)
    assert "private-marker" not in str(error.value)


@pytest.mark.parametrize(
    "declaration",
    [
        'APP_ENV="production\nAPP_PORT=5555',
        "APP_NAME='unclosed",
        "APP_PORT",
        "APP_NAME= # empty",
        "APP_NAME='  '",
        "APP_ENV=",
        "APP_PORT=1.0",
        "APP_PORT=1\napp_port=2",
        "PRIVATE_MARKER=PRIVATE_MARKER",
        "APP_HOST=0.0.0.0",
        "APP_NAME=${AUDIT_PRIVATE}",
        "APP_NAME='${AUDIT_PRIVATE:-PRIVATE_MARKER}'",
        "APP_NAME=$AUDIT_PRIVATE",
        "APP_NAME=%AUDIT_PRIVATE%",
        "APP_ENV=unknown",
        "APP_NAME=%ProgramFiles(x86)%",
        "APP_NAME=%USER-MARKER%",
    ],
)
def test_reject_before_binding(declaration, config_file, monkeypatch, capsys):
    monkeypatch.setenv("AUDIT_PRIVATE", "PRIVATE_MARKER")
    monkeypatch.setenv("APP_PORT", "8888")
    config_file.write_text(declaration, encoding="utf-8")
    with pytest.raises(SystemExit, match=r"Invalid configuration: .+") as error:
        load_settings(config_file)
    out, err = capsys.readouterr()
    assert "PRIVATE_MARKER" not in str(error.value) + out + err
    assert "AUDIT_PRIVATE" not in str(error.value) + out + err


def test_public_name_from_process_is_literal(monkeypatch):
    monkeypatch.setenv("APP_NAME", "${AUDIT_PRIVATE}")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_non_utf8_fails_safely(config_file):
    config_file.write_bytes(b"APP_NAME=\xff")
    with pytest.raises(SystemExit, match="UTF-8"):
        load_settings(config_file)
