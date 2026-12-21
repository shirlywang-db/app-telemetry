import asyncio
import json

from litestar import Litestar, get
from litestar.testing import AsyncTestClient, TestClient
from opentelemetry.trace import SpanKind

from app_telemetry.context import current_user
from app_telemetry.litestar import TelemetryPlugin

IDENTITY = {
    "x-forwarded-email": "Alice@example.com",
    "x-forwarded-preferred-username": "Alice Example",
}


def points(reader):
    data = reader.get_metrics_data()
    return {
        metric.name: metric.data.data_points
        for resource in data.resource_metrics
        for scope in resource.scope_metrics
        for metric in scope.metrics
    }


def test_requests_are_private_and_labelled(runtime):
    telemetry, spans, logs, reader = runtime

    @get("/items/{item_id:str}", opt={"feature": "review"})
    async def item(item_id: str) -> dict:
        telemetry.event("feature.completed", feature="review")
        with telemetry.dependency("sql-warehouse", "lookup"):
            pass
        return {"ok": True}

    app = Litestar([item], plugins=[TelemetryPlugin(telemetry)])
    with TestClient(app) as client:
        response = client.get("/items/private-account?secret=super-secret", headers=IDENTITY)
        assert response.status_code == 200
        assert len(response.headers["x-app-trace-id"]) == 32
    server = [span for span in spans.get_finished_spans() if span.kind == SpanKind.SERVER]
    assert len(server) == 1
    assert server[0].attributes["http.route"] == "/items/{item_id}"
    assert server[0].attributes["app.feature"] == "review"
    assert server[0].attributes["enduser.id"] == "alice@example.com"
    assert len(server[0].attributes["enduser.key"]) == 64
    assert not any(word in server[0].to_json() for word in ("super-secret", "private-account"))
    dependencies = [span for span in spans.get_finished_spans() if span.kind == SpanKind.CLIENT]
    assert dependencies[0].parent.span_id == server[0].context.span_id
    records = [
        entry.log_record
        for entry in logs.get_finished_logs()
        if entry.log_record.body == "feature.completed"
    ]
    assert records[0].trace_id == server[0].context.trace_id
    metrics = points(reader)
    for values in metrics.values():
        for point in values:
            assert not any("enduser" in key or "trace" in key for key in point.attributes)
    assert sum(point.value for point in metrics["app.http.active_requests"]) == 0


def test_unmatched_and_exception_do_not_leak(runtime):
    telemetry, spans, _, reader = runtime

    @get("/fail")
    async def fail() -> dict:
        raise RuntimeError("SECRET-prompt")

    app = Litestar([fail], plugins=[TelemetryPlugin(telemetry)])
    with TestClient(app, raise_server_exceptions=False) as client:
        assert client.get("/fail").status_code == 500
        assert client.get("/private-not-found").status_code == 404
    for span in spans.get_finished_spans():
        assert "SECRET-prompt" not in str(span.events)
        assert "private-not-found" not in str(span.attributes)
    assert {
        span.attributes["http.response.status_code"] for span in spans.get_finished_spans()
    } == {404, 500}
    assert sum(point.value for point in points(reader)["app.http.active_requests"]) == 0


def test_unsampled_parent_is_recorded(runtime):
    telemetry, spans, _, _ = runtime

    @get("/ok")
    async def ok() -> dict:
        return {}

    with TestClient(Litestar([ok], plugins=[TelemetryPlugin(telemetry)])) as client:
        response = client.get(
            "/ok",
            headers={"traceparent": "00-1234567890abcdef1234567890abcdef-1234567890abcdef-00"},
        )
        assert response.status_code == 200
    span = spans.get_finished_spans()[0]
    assert span.context.trace_id == int("1234567890abcdef1234567890abcdef", 16)
    assert span.context.trace_flags.sampled


async def test_concurrent_identity_isolation(runtime):
    telemetry, spans, _, _ = runtime
    seen = []

    @get("/work")
    async def work() -> dict:
        before = current_user.get()["enduser.id"]
        await asyncio.sleep(0.01)
        seen.append((before, current_user.get()["enduser.id"]))
        return {}

    async with AsyncTestClient(Litestar([work], plugins=[TelemetryPlugin(telemetry)])) as client:
        await asyncio.gather(
            *(
                client.get("/work", headers={"x-forwarded-email": f"user{index}@example.com"})
                for index in range(8)
            )
        )
    assert len(seen) == 8
    assert all(before == after for before, after in seen)
    assert len({span.attributes["enduser.id"] for span in spans.get_finished_spans()}) == 8
    assert current_user.get() is None


def test_browser_relay_validation_and_identity(runtime):
    telemetry, spans, _, _ = runtime
    headers = {**IDENTITY, "origin": "https://app.example"}
    app = Litestar([], plugins=[TelemetryPlugin(telemetry)])
    good = {"events": [{"name": "page_view", "page": "home", "duration_ms": 10}]}
    with TestClient(app) as client:
        assert client.post("/api/telemetry", json=good, headers=headers).status_code == 202
        assert client.post("/api/telemetry", json=good, headers=IDENTITY).status_code == 403
        assert (
            client.post(
                "/api/telemetry", json=good, headers={"origin": "https://app.example"}
            ).status_code
            == 401
        )
        bad = {"events": [{"name": "page_view", "page": "home", "email": "spoof@example.com"}]}
        assert client.post("/api/telemetry", json=bad, headers=headers).status_code == 400
        assert (
            client.post(
                "/api/telemetry", json={"events": good["events"] * 21}, headers=headers
            ).status_code
            == 400
        )
        assert (
            client.post("/api/telemetry", content=json.dumps(good), headers=headers).status_code
            == 415
        )
        assert (
            client.post(
                "/api/telemetry", json=good, headers={**headers, "sec-fetch-site": "cross-site"}
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/api/telemetry",
                content=b"x" * 32769,
                headers={**headers, "content-type": "application/json"},
            ).status_code
            == 413
        )
    ui = spans.get_finished_spans()
    assert len(ui) == 1
    assert ui[0].attributes["enduser.id"] == "alice@example.com"
