from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel

router = APIRouter()
v1 = APIRouter(prefix="/api/v1")


class Health(BaseModel):
    status: Literal["healthy"] = "healthy"
    service: Literal["jarvis"] = "jarvis"
    version: str


class RuntimeStatus(BaseModel):
    model_config = {"frozen": True}
    name: str
    version: str
    environment: str
    phase: Literal[2] = 2
    status: Literal["running"] = "running"


@router.get("/health")
async def health(request: Request) -> Health:
    return Health(version=request.app.state.public_status.version)


@v1.get("/status")
async def status(request: Request) -> RuntimeStatus:
    return request.app.state.public_status
