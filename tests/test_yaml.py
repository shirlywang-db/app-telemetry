from dataclasses import replace

import pytest
from litestar import Litestar, post
from litestar.testing import TestClient

from app_telemetry import TelemetryConfig
from app_telemetry.context import current_user, user_from_headers
from app_telemetry.litestar import TelemetryPlugin

BASE = """version: 1
telemetry:
  export: {mode: none}
  resources: {enabled: false}
  browser: {enabled: false}
  metrics:
    app.custom.questions:
      dimensions: {outcome: [ok, error]}
  routes:
    'POST /ask/{item_id}':
      feature: ask
      counter: app.custom.questions
      event: question.completed
"""


def write(tmp_path, content=BASE):
    path = tmp_path / "telemetry.yaml"
    path.write_text(content)
    return path


def test_file_plugin_measures_route_success_and_failure(tmp_path, runtime):
    old, spans, logs, reader = runtime
    plugin = TelemetryPlugin.from_file(
        write(tmp_path),
        meter_provider=old.meter_provider,
        tracer_provider=old.tracer_provider,
        logger_provider=old.logger_provider,
    )

    @post("/ask/{item_id:str}")
    async def ask(item_id: str) -> dict:
        if item_id == "failure":
            raise RuntimeError("private message")
        return {"ok": True}

    with TestClient(Litestar([ask], plugins=[plugin]), raise_server_exceptions=False) as client:
        assert client.post("/ask/good").status_code == 201
        assert client.post("/ask/failure").status_code == 500
        assert client.post("/unknown").status_code == 404
    metrics = reader.get_metrics_data()
    counters = [
        m
        for r in metrics.resource_metrics
        for s in r.scope_metrics
        for m in s.metrics
        if m.name == "app.custom.questions"
    ]
    assert len(counters) == 1
    assert {p.attributes["outcome"]: p.value for p in counters[0].data.data_points} == {
        "ok": 1,
        "error": 1,
    }
    events = [
        x.log_record for x in logs.get_finished_logs() if x.log_record.body == "question.completed"
    ]
    assert len(events) == 2
    assert {e.attributes["app.ok"] for e in events} == {True, False}
    assert all(e.trace_id for e in events)
    assert [s.attributes["app.feature"] for s in spans.get_finished_spans()][:2] == ["ask", "ask"]
    assert "private message" not in str(events)
    assert current_user.get() is None


def test_identity_defaults_and_environment_precedence(tmp_path, monkeypatch):
    monkeypatch.setenv("APP_TELEMETRY_USER_HASH_KEY", "x" * 32)
    monkeypatch.setenv("APP_TELEMETRY_ENVIRONMENT", "model")
    monkeypatch.setenv("OTEL_METRIC_EXPORT_INTERVAL", "30000")
    config = TelemetryConfig.from_file(
        write(
            tmp_path,
            """version: 1
telemetry:
  environment: proof
  export: {mode: none, interval_ms: 10000}
  identity: {trust_proxy_headers: true, hash_key_env: APP_TELEMETRY_USER_HASH_KEY}
""",
        )
    )
    identity = user_from_headers({"x-forwarded-email": "alice@example.com"}, config)
    assert set(identity) == {"enduser.key"}
    assert config.environment == "proof" and config.export_interval_ms == 10000
    assert (
        TelemetryConfig.from_file(tmp_path / "telemetry.yaml", environment="serve").environment
        == "serve"
    )
    assert (
        user_from_headers(
            {"x-forwarded-email": "alice@example.com"}, replace(config, identity_mode="none")
        )
        == {}
    )


@pytest.mark.parametrize(
    "content",
    [
        "version: 2\ntelemetry: {}",
        "version: true\ntelemetry: {}",
        "version: 1\ntelemetry: {unknown: true}",
        "version: 1\ntelemetry: {export: {mode: none, mode: console}}",
        'version: 1\ntelemetry: {resources: {enabled: "false"}}',
        'version: 1\ntelemetry: {requests: {exclude: ["/assets/*"]}}',
        "version: 1\ntelemetry: {identity: {hash_key: plaintext}}",
        "version: 1\ntelemetry: {identity: {hash_key_env: MISSING_DEMO_SECRET, trust_proxy_headers: true}}",
        "version: 1\ntelemetry: {resources: {sample_seconds: .nan}}",
        "version: 1\ntelemetry: {browser: {events: page_view}}",
        "version: 1\ntelemetry: {dependencies: {http: []}}",
        BASE.replace("counter: app.custom.questions", "counter: app.custom.undeclared"),
        BASE.replace("feature: ask", "feature: ask\n      outcome_from: response_body"),
        BASE.replace("outcome: [ok, error]", "email: [alice]"),
        "version: 1\ntelemetry: {resources: &loop {enabled: *loop}}",
        "version: 1\ntelemetry: !!python/object:bad {}",
    ],
)
def test_invalid_configs_fail_before_runtime(tmp_path, content):
    with pytest.raises(ValueError):
        TelemetryConfig.from_file(write(tmp_path, content))


def test_missing_and_oversize_files(tmp_path):
    with pytest.raises(FileNotFoundError):
        TelemetryConfig.from_file(tmp_path / "missing.yaml")
    with pytest.raises(ValueError):
        TelemetryConfig.from_file(write(tmp_path, "x" * 65537))


def test_subprocess_override_does_not_require_identity_secret(tmp_path, monkeypatch):
    monkeypatch.delenv("MISSING_DEMO_SECRET", raising=False)
    config = TelemetryConfig.from_file(
        write(
            tmp_path,
            """version: 1
telemetry:
  export: {mode: none}
  identity:
    mode: pseudonymous
    trust_proxy_headers: true
    hash_key_env: MISSING_DEMO_SECRET
""",
        ),
        trust_proxy_headers=False,
        collect_resources=False,
        enable_browser_relay=False,
    )
    assert not config.trust_proxy_headers and config.user_hash_key == ""
