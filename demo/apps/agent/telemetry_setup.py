"""One shared runtime, with policy and standard measurements declared in YAML."""

import os
from pathlib import Path

from app_telemetry import Telemetry, TelemetryConfig
from app_telemetry.litestar import TelemetryPlugin as TelemetryPlugin

# MCP child processes inherit context; only the parent collects container/process metrics.
subprocess_overrides = (
    {"enable_browser_relay": False, "collect_resources": False, "trust_proxy_headers": False}
    if os.getenv("APP_TELEMETRY_SUBPROCESS") == "1"
    else {}
)
telemetry = Telemetry(
    TelemetryConfig.from_file(
        Path(__file__).with_name("telemetry.yaml"),
        **subprocess_overrides,
    )
)
