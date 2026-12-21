import math

import pytest

from app_telemetry import MetricDefinition, Telemetry, TelemetryConfig
from app_telemetry.browser import accept_browser_events
from app_telemetry.context import user_from_headers


@pytest.mark.parametrize("kind", ["counter", "histogram", "gauge"])
def test_custom_metrics_are_bounded(kind):
    definition = MetricDefinition(
        name="app.custom.items", kind=kind, dimensions={"outcome": ("ok", "error")}
    )
    telemetry = Telemetry(
        TelemetryConfig(export_mode="none", collect_resources=False, custom_metrics=(definition,))
    )
    telemetry.record("app.custom.items", 1, outcome="ok")
    for value in (math.nan, math.inf, -1, True, "123"):
        with pytest.raises(ValueError):
            telemetry.record("app.custom.items", value, outcome="ok")
    with pytest.raises(ValueError):
        telemetry.record("app.custom.items", 1, email="user@example.com")
    with pytest.raises(ValueError):
        telemetry.record("not-configured", 1)
    telemetry.shutdown()


def test_config_requires_identity_trust_and_secret():
    with pytest.raises(ValueError):
        TelemetryConfig(trust_proxy_headers=True)
    assert user_from_headers({"x-forwarded-email": "alice@example.com"}, TelemetryConfig()) == {}
    with pytest.raises(ValueError):
        MetricDefinition(name="app.custom.test", dimensions={"enduser.id": ("alice",)})
    with pytest.raises(ValueError):
        TelemetryConfig(nominal_cpu_cores=0)
    with pytest.raises(ValueError):
        TelemetryConfig(browser_origins=("https://app.example/path",))


def test_lifecycle_idempotent_and_safe_events(runtime):
    telemetry, _, logs, _ = runtime
    telemetry.start()
    telemetry.start()
    with pytest.raises(ValueError):
        telemetry.event("arbitrary text", feature="review")
    telemetry.shutdown()
    telemetry.shutdown()
    assert [record.log_record.body for record in logs.get_finished_logs()] == [
        "app.start",
        "app.stop",
    ]
    with pytest.raises(RuntimeError):
        telemetry.start()


@pytest.mark.parametrize(
    "event",
    [
        {"name": "page_view", "page": "/private/123"},
        {"name": "page_view", "page": "home", "duration_ms": math.nan},
        {
            "name": "page_view",
            "page": "home",
            "traceparent": "00-" + "0" * 32 + "-1234567890abcdef-01",
        },
        {"name": "page_view", "page": "home", "ok": "yes"},
        {"name": ["page_view"], "page": "home"},
    ],
)
def test_browser_rejects_invalid_batch_without_partial_emission(runtime, event):
    telemetry, spans, _, _ = runtime
    with pytest.raises((ValueError, TypeError)):
        accept_browser_events(telemetry, {"events": [{"name": "page_view", "page": "home"}, event]})
    assert not spans.get_finished_spans()


def test_browser_preserves_trace_context(runtime):
    telemetry, spans, _, _ = runtime
    accept_browser_events(
        telemetry,
        {
            "events": [
                {
                    "name": "feature_used",
                    "page": "home",
                    "traceparent": "00-1234567890abcdef1234567890abcdef-1234567890abcdef-01",
                }
            ]
        },
    )
    span = spans.get_finished_spans()[0]
    assert span.parent.span_id == int("1234567890abcdef", 16)


def test_dependency_exception_payload_not_exported(runtime):
    telemetry, spans, _, _ = runtime
    with pytest.raises(RuntimeError):
        with telemetry.dependency("llm", "generate"):
            raise RuntimeError("SECRET prompt")
    span = spans.get_finished_spans()[0]
    assert not span.events
    assert span.status.description is None
    assert span.attributes["app.ok"] is False
