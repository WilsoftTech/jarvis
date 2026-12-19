import os
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Literal

from dotenv.parser import parse_stream
from pydantic import BaseModel, Field, ValidationError, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from ..version import VERSION


class ConfigurationError(ValueError):
    """Safe to show at startup. Never include file contents or unknown key names."""


class _Values(BaseModel):
    model_config = SettingsConfigDict(
        hide_input_in_errors=True,
        frozen=True,
        str_strip_whitespace=True,
    )

    app_name: str = Field(default="JARVIS", min_length=1, max_length=64)
    app_version: str = Field(default=VERSION, pattern=r"^\d+\.\d+\.\d+$")
    app_env: Literal["development", "test", "production"] = "development"
    app_host: Literal["127.0.0.1", "::1"] = "127.0.0.1"
    app_port: int = Field(default=8765, ge=1, le=65535)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"

    @field_validator("app_name")
    @classmethod
    def literal_name(cls, value: str) -> str:
        if not value.isprintable() or re.search(r"\$[\w{(]|%[^%]+%", value):
            raise ValueError("Expected literal public metadata")
        return value

    @field_validator("app_port", mode="before")
    @classmethod
    def decimal_port(cls, value: object) -> int | str:
        if type(value) is int or (isinstance(value, str) and re.fullmatch("[0-9]+", value.strip())):
            return value
        raise ValueError("Expected a decimal port")


def _read_file(path: Path) -> dict:
    values = {}
    try:
        with path.open(encoding="utf-8-sig") as stream:
            # Consume raw bindings before dotenv can expand references or collapse duplicates.
            for item in parse_stream(stream):
                line = item.original.line + item.original.string.removesuffix("\n").count("\n")
                if item.error:
                    raise ConfigurationError(f"Malformed declaration on line {line}")
                if item.key is None:
                    continue
                key = item.key.lower()
                if key not in _Values.model_fields:
                    raise ConfigurationError(f"Unsupported key on line {line}")
                if key in values:
                    raise ConfigurationError(f"Duplicate {key.upper()} on line {line}")
                if not item.value or not item.value.strip():
                    raise ConfigurationError(f"Missing {key.upper()} on line {line}")
                values[key] = item.value
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeError):
        raise ConfigurationError("Cannot read UTF-8 configuration file") from None

    # Even a higher-priority override must not mask a broken deployment file.
    return _Values.model_validate(values).model_dump(exclude_unset=True)


CODE_ROOT = Path(__file__).resolve().parents[3]
BUNDLE_ID = "com.wilsoftlabs.jarvis"
# Present only in an installed release. Written by scripts/build_release.py.
RELEASE_MANIFEST = "release.json"


def resolve_home(code_root: Path = CODE_ROOT, environ: Mapping[str, str] = os.environ) -> Path:
    """The folder holding .env and data/: the checkout, or the per-user folder when installed.

    The installer replaces program files on upgrade and rollback. Keeping data outside them
    means neither touches it, and the uninstaller removes it only when the user asks.
    """
    if not (code_root / RELEASE_MANIFEST).is_file():
        return code_root
    base = environ.get("LOCALAPPDATA", "")
    if not base or not Path(base).is_absolute():
        raise RuntimeError("An installed JARVIS needs LOCALAPPDATA to be an absolute path")
    return Path(base) / BUNDLE_ID


HOME = resolve_home()
DEFAULT_FILE = HOME / ".env"


class Settings(BaseSettings, _Values):
    def __init__(self, _env_file: Path | str | None = DEFAULT_FILE, **overrides) -> None:
        # Disable the eager interpolating dotenv source. BaseSettings reads process
        # variables for fields not supplied via constructor arguments.
        file_values = _read_file(Path(_env_file)) if _env_file is not None else {}
        for name in os.environ:
            file_values.pop(name.lower(), None)
        super().__init__(_env_file=None, **(file_values | overrides))


def load_settings(env_file: Path = DEFAULT_FILE) -> Settings:
    try:
        return Settings(_env_file=env_file)
    except ConfigurationError as exc:
        raise SystemExit(f"Invalid configuration: {exc}") from None
    except ValidationError as exc:
        fields = [
            err["loc"][0].upper()
            for err in exc.errors(include_input=False)
            if err["loc"] and err["loc"][0] in Settings.model_fields
        ]
        raise SystemExit("Invalid configuration: " + ", ".join(fields)) from None
