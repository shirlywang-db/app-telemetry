"""Versioned declarative configuration. No code imports, expressions or arbitrary env expansion."""

import os
import re
from pathlib import Path

import yaml

from .config import MetricDefinition, RouteRule, TelemetryConfig


class ConfigLoader(yaml.SafeLoader):
    def compose_node(self, parent, index):
        if self.check_event(yaml.AliasEvent):
            raise ValueError("YAML aliases are not supported")
        if len(self.anchors) > 0:
            raise ValueError("YAML anchors are not supported")
        return super().compose_node(parent, index)

    def construct_mapping(self, node, deep=False):
        result = {}
        for key_node, value_node in node.value:
            key = self.construct_object(key_node, deep=deep)
            if not isinstance(key, str) or key in result:
                raise ValueError("Configuration keys must be unique strings")
            result[key] = self.construct_object(value_node, deep=deep)
        return result


def mapping(value, allowed, where):
    if not isinstance(value, dict) or set(value) - set(allowed):
        raise ValueError(f"Unknown or invalid fields in {where}")
    return value


def strings(value):
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise ValueError("Expected a list of strings")
    return tuple(value)


def boolean(value):
    if type(value) is not bool:
        raise ValueError("Expected a YAML boolean")
    return value


def number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("Expected a number")
    return value


def env(name, required=False):
    if not isinstance(name, str) or not re.fullmatch(r"[A-Z][A-Z0-9_]{0,79}", name):
        raise ValueError("Expected an environment variable name")
    value = os.getenv(name, "")
    if required and not value:
        raise ValueError(f"Required environment variable {name} is missing")
    return value


def load_config(path, **overrides):
    raw = Path(path).read_bytes()
    if len(raw) > 65536:
        raise ValueError("Telemetry configuration exceeds 64 KiB")
    try:
        document = yaml.load(raw, Loader=ConfigLoader)
    except (yaml.YAMLError, RecursionError) as error:
        raise ValueError("Invalid telemetry YAML") from error
    mapping(document, {"version", "telemetry"}, "document")
    if type(document.get("version")) is not int or document["version"] != 1:
        raise ValueError("Expected configuration version: 1")
    settings = mapping(
        document.get("telemetry"),
        {
            "service_name",
            "environment",
            "export",
            "identity",
            "requests",
            "resources",
            "browser",
            "features",
            "events",
            "metrics",
            "routes",
            "dependency_operations",
        },
        "telemetry",
    )
    values = {}
    for key in ("service_name", "environment"):
        if key in settings:
            values[key] = settings[key]
    for source, target in (
        ("features", "features"),
        ("events", "event_names"),
        ("dependency_operations", "dependency_operations"),
    ):
        if source in settings:
            values[target] = strings(settings[source])
    export = mapping(settings.get("export", {}), {"mode", "interval_ms"}, "export")
    if "mode" in export:
        values["export_mode"] = export["mode"]
    if "interval_ms" in export:
        interval = number(export["interval_ms"])
        if type(interval) is not int:
            raise ValueError("interval_ms must be an integer")
        values["export_interval_ms"] = interval
    identity = mapping(
        settings.get("identity", {}), {"mode", "trust_proxy_headers", "hash_key_env"}, "identity"
    )
    values["identity_mode"] = identity.get("mode", "pseudonymous")
    if "trust_proxy_headers" in identity:
        values["trust_proxy_headers"] = boolean(identity["trust_proxy_headers"])
    if "hash_key_env" in identity:
        values["user_hash_key"] = env(
            identity["hash_key_env"],
            required=overrides.get(
                "trust_proxy_headers", identity.get("trust_proxy_headers", False)
            ),
        )
    requests = mapping(settings.get("requests", {}), {"exclude"}, "requests")
    if "exclude" in requests:
        values["excluded_routes"] = strings(requests["exclude"])
        if any(
            not route.startswith("/") or "*" in route or "?" in route
            for route in values["excluded_routes"]
        ):
            raise ValueError(
                "Excluded routes must be exact absolute paths; globs are not supported"
            )
    resources = mapping(
        settings.get("resources", {}),
        {"enabled", "sample_seconds", "nominal_cpu_cores", "nominal_memory_bytes"},
        "resources",
    )
    for key, target in (
        ("enabled", "collect_resources"),
        ("sample_seconds", "sample_interval_seconds"),
        ("nominal_cpu_cores", "nominal_cpu_cores"),
        ("nominal_memory_bytes", "nominal_memory_bytes"),
    ):
        if key in resources:
            values[target] = boolean(resources[key]) if key == "enabled" else number(resources[key])
    browser = mapping(
        settings.get("browser", {}),
        {"enabled", "events", "pages", "origins", "origin_env", "path"},
        "browser",
    )
    if "enabled" in browser:
        values["enable_browser_relay"] = boolean(browser["enabled"])
    for key, target in (
        ("events", "browser_events"),
        ("pages", "browser_pages"),
        ("origins", "browser_origins"),
    ):
        if key in browser:
            values[target] = strings(browser[key])
    if "origin_env" in browser:
        origin = env(browser["origin_env"])
        values["browser_origins"] = (
            *values.get("browser_origins", ()),
            *((origin,) if origin else ()),
        )
    if "path" in browser:
        values["browser_path"] = browser["path"]
    definitions = []
    metrics = mapping(
        settings.get("metrics", {}),
        set(settings.get("metrics", {})) if isinstance(settings.get("metrics", {}), dict) else (),
        "metrics",
    )
    for name, spec in metrics.items():
        mapping(spec, {"kind", "unit", "dimensions"}, "metric")
        dimensions = spec.get("dimensions", {})
        if not isinstance(dimensions, dict):
            raise ValueError("Metric dimensions must be a mapping")
        definitions.append(
            MetricDefinition(
                name=name,
                kind=spec.get("kind", "counter"),
                unit=spec.get("unit", "1"),
                dimensions={key: strings(value) for key, value in dimensions.items()},
            )
        )
    rules = []
    routes = settings.get("routes", {})
    if not isinstance(routes, dict):
        raise ValueError("routes must be a mapping")
    for route, spec in routes.items():
        mapping(spec, {"feature", "counter", "event", "outcome_from"}, "route")
        if spec.get("outcome_from", "http_status") != "http_status":
            raise ValueError("Only outcome_from: http_status is supported")
        rules.append(
            RouteRule(
                route=route,
                feature=spec.get("feature"),
                counter=spec.get("counter"),
                event=spec.get("event"),
            )
        )
    values["features"] = (
        tuple(dict.fromkeys((*values.get("features", ()), *(rule.feature for rule in rules))))
        if rules
        else values.get("features", ("review",))
    )
    values["event_names"] = tuple(
        dict.fromkeys(
            (
                *values.get("event_names", ("feature.completed",)),
                *(rule.event for rule in rules if rule.event),
            )
        )
    )
    values.update(custom_metrics=tuple(definitions), routes=tuple(rules))
    # Explicit YAML overrides environment defaults; explicit Python overrides win last.
    return TelemetryConfig.from_env(**(values | overrides))
