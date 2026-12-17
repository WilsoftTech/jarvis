import logging
import os
import re
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from .api.ask import private_routes
from .api.health import RuntimeStatus, router, v1
from .core.config import DEFAULT_FILE, ConfigurationError, Settings, load_settings
from .core.logging import configure_logging
from .inference import Ollama, Provider

logger = logging.getLogger("jarvis")


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("application_startup")
    try:
        yield
    finally:
        logger.info("application_shutdown")


def create_app(
    settings: Settings | None = None, *, token: str | None = None, provider: Provider | None = None
) -> FastAPI:
    settings = settings or Settings()
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        lifespan=lifespan,
        openapi_url=None,
    )
    app.state.public_status = RuntimeStatus(
        name=settings.app_name, version=settings.app_version, environment=settings.app_env
    )
    app.include_router(router)
    app.include_router(v1)
    if token is not None:
        if not re.fullmatch("[a-f0-9]{64}", token):
            raise ConfigurationError("Invalid session token format")
        app.include_router(private_routes(token, provider or Ollama()))

    @app.exception_handler(Exception)
    async def internal_error(request: Request, exc: Exception) -> JSONResponse:
        logger.error("request_failed")
        return JSONResponse({"detail": "Internal server error"}, status_code=500)

    return app


def main(env_file: Path = DEFAULT_FILE) -> None:
    try:
        settings = load_settings(env_file)
        app = create_app(settings, token=os.environ.get("JARVIS_API_TOKEN"))
    except ConfigurationError as exc:
        raise SystemExit(f"Invalid configuration: {exc}") from None

    configure_logging(settings.log_level)
    host = settings.app_host
    address = f"[{host}]" if ":" in host else host
    print(f"Starting JARVIS at http://{address}:{settings.app_port} (Ctrl+C to stop)", flush=True)
    uvicorn.run(
        app,
        host=host,
        port=settings.app_port,
        access_log=False,
        log_config=None,
        proxy_headers=False,
        ws="none",
        lifespan="on",
    )


if __name__ == "__main__":
    main()
