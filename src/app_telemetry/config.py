"""Explicit, bounded configuration. Unknown resource limits remain unknown."""

from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass, field
from typing import Literal
from urllib.parse import urlsplit

LABEL = re.compile(r"^[A-Za-z][A-Za-z0-9_.:-]{0,79}$")
RESERVED_DIMENSIONS = {"user", "email", "userid", "user_id", "trace_id", "span_id", "request_id"}


@dataclass(frozen=True)
class RouteRule:
    route: str
    feature: str
    counter: str | None = None
    event: str | None = None

    def __post_init__(self):
        if not isinstance(self.route, str) or not re.fullmatch(
            r"(GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS) /[^?#\s]{0,199}", self.route
        ):
            raise ValueError("Route rules require METHOD and an exact route template")
        label(self.feature)
        if self.counter is not None:
            label(self.counter)
        if self.event is not None:
            label(self.event)


def label(value: str) -> str:
    if not isinstance(value, str) or not LABEL.fullmatch(value):
        raise ValueError("Expected a static identifier of at most 80 characters")
    return value


@dataclass(frozen=True)
class MetricDefinition:
    name: str
    kind: Literal["counter", "histogram", "gauge"] = "counter"
    unit: str = "1"
    dimensions: dict[str, tuple[str, ...]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        label(self.name)
        if not self.name.startswith("app.custom."):
            raise ValueError("Custom metrics must start with app.custom.")
        if self.kind not in {"counter", "histogram", "gauge"}:
            raise ValueError("Unknown metric kind")
        if not re.fullmatch(r"[A-Za-z0-9{}./_-]{1,32}", self.unit):
            raise ValueError("Invalid metric unit")
        cardinality = 1
        if len(self.dimensions) > 4:
            raise ValueError("At most four custom dimensions are permitted")
        for key, values in self.dimensions.items():
            label(key)
            if key.lower() in RESERVED_DIMENSIONS or key.lower().startswith("enduser"):
                raise ValueError("Identity and correlation IDs cannot be metric dimensions")
            if not values or len(values) > 20 or len(set(values)) != len(values):
                raise ValueError("Declare 1-20 distinct values per dimension")
            for value in values:
                label(value)
            cardinality *= len(values)
        if cardinality > 200:
            raise ValueError("A custom metric may have at most 200 dimension combinations")


@dataclass(frozen=True)
class TelemetryConfig:
    service_name: str = "databricks-app"
    environment: str = "local"
    export_mode: Literal["otlp", "console", "none"] = "otlp"
    export_interval_ms: int = 30_000
    sample_interval_seconds: float = 5.0
    collect_resources: bool = True
    nominal_cpu_cores: float | None = None
    nominal_memory_bytes: int | None = None
    trust_proxy_headers: bool = False
    identity_mode: Literal["readable", "pseudonymous", "none"] = "readable"
    user_hash_key: str = field(default="", repr=False)
    browser_events: tuple[str, ...] = ("page_view", "feature_used", "js_error", "web_vital")
    browser_pages: tuple[str, ...] = ("home",)
    browser_origins: tuple[str, ...] = ()
    browser_path: str = "/api/telemetry"
    enable_browser_relay: bool = True
    excluded_routes: tuple[str, ...] = ("/health", "/healthz", "/api/health")
    event_names: tuple[str, ...] = ("feature.completed",)
    features: tuple[str, ...] = ("review",)
    dependency_operations: tuple[str, ...] = ("lookup", "query", "generate", "run", "call")
    custom_metrics: tuple[MetricDefinition, ...] = ()
    routes: tuple[RouteRule, ...] = ()

    def __post_init__(self) -> None:
        label(self.service_name)
        label(self.environment)
        if self.identity_mode not in {"readable", "pseudonymous", "none"}:
            raise ValueError("Unknown identity mode")
        if self.export_mode not in {"otlp", "console", "none"}:
            raise ValueError("export_mode must be otlp, console or none")
        if not 1_000 <= self.export_interval_ms <= 60_000:
            raise ValueError("Export interval must be 1000-60000 milliseconds")
        if (
            not math.isfinite(self.sample_interval_seconds)
            or not 0.5 <= self.sample_interval_seconds <= 60
        ):
            raise ValueError("Sample interval must be 0.5-60 seconds")
        for value in (self.nominal_cpu_cores, self.nominal_memory_bytes):
            if value is not None and (not math.isfinite(value) or value <= 0):
                raise ValueError("Nominal resource limits must be positive and finite")
        if self.trust_proxy_headers and len(self.user_hash_key.encode()) < 32:
            raise ValueError(
                "Trusted identity requires a secret user_hash_key of at least 32 bytes"
            )
        for values in (
            self.browser_events,
            self.browser_pages,
            self.event_names,
            self.features,
            self.dependency_operations,
        ):
            if len(values) > 100 or len(set(values)) != len(values):
                raise ValueError("Identifier allowlists must be unique and at most 100 entries")
            for value in values:
                label(value)
        for origin in self.browser_origins:
            parsed = urlsplit(origin)
            if (
                parsed.scheme not in {"https", "http"}
                or not parsed.netloc
                or parsed.path
                or parsed.query
                or parsed.fragment
                or parsed.username
            ):
                raise ValueError("Origins must contain only scheme and host, with optional port")
        if not re.fullmatch(r"/[a-zA-Z0-9/_-]{1,100}", self.browser_path):
            raise ValueError("Browser path must be a static absolute path")
        names = [definition.name for definition in self.custom_metrics]
        if len(names) > 50 or len(names) != len(set(names)):
            raise ValueError("Declare at most 50 uniquely named custom metrics")
        if len(self.routes) > 200 or len({r.route for r in self.routes}) != len(self.routes):
            raise ValueError("Declare at most 200 unique route rules")
        definitions = {d.name: d for d in self.custom_metrics}
        for rule in self.routes:
            if rule.feature not in self.features or (
                rule.event and rule.event not in self.event_names
            ):
                raise ValueError("Route features/events must be declared")
            if rule.counter:
                definition = definitions.get(rule.counter)
                if (
                    not definition
                    or definition.kind != "counter"
                    or definition.dimensions != {"outcome": ("ok", "error")}
                ):
                    raise ValueError("Route counters require a counter with outcome: [ok, error]")

    @classmethod
    def from_file(cls, path, **overrides):
        from .yaml_config import load_config

        return load_config(path, **overrides)

    @classmethod
    def from_env(cls, **overrides: object) -> TelemetryConfig:
        values = dict(
            service_name=os.getenv("OTEL_SERVICE_NAME")
            or os.getenv("DATABRICKS_APP_NAME", "databricks-app"),
            environment=os.getenv("APP_TELEMETRY_ENVIRONMENT", "local"),
            export_mode=os.getenv("APP_TELEMETRY_EXPORT_MODE", "otlp"),
            export_interval_ms=int(os.getenv("OTEL_METRIC_EXPORT_INTERVAL", "30000")),
            sample_interval_seconds=float(os.getenv("APP_TELEMETRY_SAMPLE_SECONDS", "5")),
            trust_proxy_headers=os.getenv("APP_TELEMETRY_TRUST_PROXY_HEADERS", "false").lower() == "true",
            user_hash_key=os.getenv("APP_TELEMETRY_USER_HASH_KEY", ""),
            browser_origins=tuple(filter(None, os.getenv("APP_TELEMETRY_BROWSER_ORIGINS", "").split(","))),
            nominal_cpu_cores=float(os.environ["APP_TELEMETRY_APP_VCPUS"])
            if "APP_TELEMETRY_APP_VCPUS" in os.environ
            else None,
            nominal_memory_bytes=int(os.environ["APP_TELEMETRY_APP_MEMORY_BYTES"])
            if "APP_TELEMETRY_APP_MEMORY_BYTES" in os.environ
            else None,
        )
        return cls(**(values | overrides))
