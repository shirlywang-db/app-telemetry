"""Real loopback gRPC and HTTP/Protobuf collector tests, without Databricks credentials."""

import threading
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import grpc
import pytest
from litestar import Litestar, get
from litestar.testing import TestClient
from opentelemetry.proto.collector.logs.v1 import logs_service_pb2, logs_service_pb2_grpc
from opentelemetry.proto.collector.metrics.v1 import metrics_service_pb2, metrics_service_pb2_grpc
from opentelemetry.proto.collector.trace.v1 import trace_service_pb2, trace_service_pb2_grpc

from app_telemetry import MetricDefinition, Telemetry, TelemetryConfig
from app_telemetry.litestar import TelemetryPlugin


@pytest.fixture(params=["http/protobuf", "grpc"])
def receiver(request, monkeypatch):
    received = {"metrics": [], "traces": [], "logs": []}
    for key in list(__import__("os").environ):
        if key.startswith("OTEL_"):
            monkeypatch.delenv(key)
    if request.param == "http/protobuf":
        decoders = {
            "metrics": metrics_service_pb2.ExportMetricsServiceRequest,
            "traces": trace_service_pb2.ExportTraceServiceRequest,
            "logs": logs_service_pb2.ExportLogsServiceRequest,
        }

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                signal = self.path.rsplit("/", 1)[-1]
                data = self.rfile.read(int(self.headers["Content-Length"]))
                received[signal].append(decoders[signal].FromString(data))
                self.send_response(200)
                self.send_header("Content-Type", "application/x-protobuf")
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        endpoint = f"http://127.0.0.1:{server.server_port}"
    else:

        class Metrics(metrics_service_pb2_grpc.MetricsServiceServicer):
            def Export(self, request, context):
                received["metrics"].append(request)
                return metrics_service_pb2.ExportMetricsServiceResponse()

        class Traces(trace_service_pb2_grpc.TraceServiceServicer):
            def Export(self, request, context):
                received["traces"].append(request)
                return trace_service_pb2.ExportTraceServiceResponse()

        class Logs(logs_service_pb2_grpc.LogsServiceServicer):
            def Export(self, request, context):
                received["logs"].append(request)
                return logs_service_pb2.ExportLogsServiceResponse()

        server = grpc.server(ThreadPoolExecutor(max_workers=3))
        metrics_service_pb2_grpc.add_MetricsServiceServicer_to_server(Metrics(), server)
        trace_service_pb2_grpc.add_TraceServiceServicer_to_server(Traces(), server)
        logs_service_pb2_grpc.add_LogsServiceServicer_to_server(Logs(), server)
        port = server.add_insecure_port("127.0.0.1:0")
        assert port
        endpoint = f"http://127.0.0.1:{port}"
        server.start()
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", endpoint)
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_PROTOCOL", request.param)
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_TIMEOUT", "2")
    yield received
    if request.param == "http/protobuf":
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
    else:
        server.stop(grace=0).wait(timeout=2)


def test_all_signals_export_as_real_otlp(receiver, monkeypatch):
    monkeypatch.setenv(
        "OTEL_RESOURCE_ATTRIBUTES", "app.name=wire-test,enduser.id=should-not-be-a-resource"
    )
    telemetry = Telemetry(
        TelemetryConfig(
            service_name="wire-test",
            collect_resources=False,
            export_interval_ms=60_000,
            custom_metrics=(MetricDefinition(name="app.custom.items"),),
        )
    )

    @get("/work")
    async def work() -> dict:
        telemetry.record("app.custom.items", 7)
        telemetry.event("feature.completed", feature="review")
        return {"ok": True}

    with TestClient(Litestar([work], plugins=[TelemetryPlugin(telemetry)])) as client:
        assert client.get("/work?secret=never-export-this").status_code == 200
    assert all(receiver.values())
    metrics = [
        metric
        for batch in receiver["metrics"]
        for resource in batch.resource_metrics
        for scope in resource.scope_metrics
        for metric in scope.metrics
    ]
    custom = next(metric for metric in metrics if metric.name == "app.custom.items")
    assert custom.sum.data_points[0].as_int == 7
    spans = [
        span
        for batch in receiver["traces"]
        for resource in batch.resource_spans
        for scope in resource.scope_spans
        for span in scope.spans
    ]
    assert spans[0].name == "GET /work"
    records = [
        record
        for batch in receiver["logs"]
        for resource in batch.resource_logs
        for scope in resource.scope_logs
        for record in scope.log_records
    ]
    event = next(record for record in records if record.body.string_value == "feature.completed")
    assert event.trace_id == spans[0].trace_id
    assert "never-export-this" not in str(receiver)
    assert "should-not-be-a-resource" not in str(receiver)
