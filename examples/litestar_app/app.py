"""Common telemetry and request counters are declared in telemetry.yaml."""

import os
from pathlib import Path

from litestar import Litestar, get, post

from app_telemetry.litestar import TelemetryPlugin


@get("/api/health")
async def health() -> dict:
    return {"healthy": True}


@get("/api/example")
async def example() -> dict:
    return {"ok": True}


@post("/api/review", status_code=200)
async def review() -> dict:
    return {"ok": True}


app = Litestar(
    [health, example, review],
    plugins=[
        TelemetryPlugin.from_file(
            Path(__file__).with_name("telemetry.yaml"),
            config_overrides={"export_mode": os.getenv("APP_TELEMETRY_EXPORT_MODE", "console")},
        )
    ],
)
