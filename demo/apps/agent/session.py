"""Claude CLI/FastMCP launch settings. Tokens remain in process environments."""

import os
import sys

from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

from app_telemetry.context import current_user


def session_env():
    carrier = {}
    TraceContextTextMapPropagator().inject(carrier)
    return {
        "APP_TELEMETRY_PARENT_TRACEPARENT": carrier.get("traceparent", ""),
        "APP_TELEMETRY_SESSION_USER_KEY": (current_user.get() or {}).get("enduser.key", ""),
        "CLAUDE_CODE_ENABLE_TELEMETRY": "0",
        "OTEL_LOG_USER_PROMPTS": "0",
        "OTEL_LOG_TOOL_CONTENT": "0",
    }


def mcp_server(name, script):
    # The MCP config never contains the user's bearer token or identity. It inherits them
    # from the CLI environment. No broad CLI content telemetry is enabled in this rebuild.
    allowed = {
        "DATABRICKS_HOST",
        "DATABRICKS_WAREHOUSE_ID",
        "TREATY_TABLE",
        "OTEL_SERVICE_NAME",
        "OTEL_EXPORTER_OTLP_ENDPOINT",
        "OTEL_EXPORTER_OTLP_PROTOCOL",
        "APP_TELEMETRY_EXPORT_MODE",
        "APP_TELEMETRY_ENVIRONMENT",
    }
    settings = {key: value for key, value in os.environ.items() if key in allowed}
    settings["OTEL_BSP_SCHEDULE_DELAY"] = "200"
    settings["OTEL_BLRP_SCHEDULE_DELAY"] = "200"
    settings["APP_TELEMETRY_SUBPROCESS"] = "1"
    # Child attribution is the inherited pseudonymous context. Never serialize the
    # HMAC secret into the MCP config, which the CLI can pass on its command line.
    settings["APP_TELEMETRY_TRUST_PROXY_HEADERS"] = "false"
    return {"type": "stdio", "command": sys.executable, "args": [script], "env": settings}
