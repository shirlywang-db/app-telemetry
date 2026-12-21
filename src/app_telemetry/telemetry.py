"""Owned OTel providers, bounded custom metrics and payload-free application events."""

from __future__ import annotations

import math
import os
import threading
import time
from contextlib import contextmanager
from typing import Iterator

from opentelemetry import context, trace
from opentelemetry.logs import LogRecord, SeverityNumber
from opentelemetry.sdk.logs import LoggerProvider
from opentelemetry.sdk.logs.export import BatchLogRecordProcessor, ConsoleLogRecordExporter
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import ConsoleMetricExporter, PeriodicExportingMetricReader
from opentelemetry.sdk.metrics.view import ExplicitBucketHistogramAggregation, View
from opentelemetry.sdk.resources import OTELResourceDetector, Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter
from opentelemetry.sdk.trace.sampling import ALWAYS_ON
from opentelemetry.sdk.version import __version__ as sdk_version
from opentelemetry.trace import SpanKind, StatusCode

from . import __version__
from .config import TelemetryConfig
from .context import current_user
from .resource import AppResourceDetector

DEPENDENCIES = frozenset(
    {"sql-warehouse", "lakebase", "llm", "model-serving", "databricks-app", "jobs", "other"}
)


def _exporter(signal: str):
    protocol = os.getenv(
        f"OTEL_EXPORTER_OTLP_{signal.upper()}_PROTOCOL",
        os.getenv("OTEL_EXPORTER_OTLP_PROTOCOL", "grpc"),
    )
    if not (
        os.getenv(f"OTEL_EXPORTER_OTLP_{signal.upper()}_ENDPOINT")
        or os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT")
    ):
        raise ValueError(
            f"No OTLP {signal} endpoint configured; enable native Apps telemetry or use console mode"
        )
    if protocol == "grpc":
        from opentelemetry.exporter.otlp.proto.grpc.log_exporter import OTLPLogExporter
        from opentelemetry.exporter.otlp.proto.grpc.metric_exporter import OTLPMetricExporter
        from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
    elif protocol == "http/protobuf":
        from opentelemetry.exporter.otlp.proto.http.log_exporter import OTLPLogExporter
        from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    else:
        raise ValueError("Only OTLP grpc and http/protobuf protocols are supported")
    return {"metrics": OTLPMetricExporter, "traces": OTLPSpanExporter, "logs": OTLPLogExporter}[
        signal
    ]()


class Telemetry:
    def __init__(
        self,
        config: TelemetryConfig,
        *,
        meter_provider=None,
        tracer_provider=None,
        logger_provider=None,
    ):
        self.config = config
        self._owned = []
        platform_attributes = OTELResourceDetector().detect().attributes
        resource = (
            Resource(
                {
                    **{
                        key: value
                        for key, value in platform_attributes.items()
                        if key in {"app.name", "app.id", "workspace.id"}
                    },
                    "telemetry.sdk.name": "opentelemetry",
                    "telemetry.sdk.language": "python",
                    "telemetry.sdk.version": sdk_version,
                }
            )
            .merge(AppResourceDetector().detect())
            .merge(
                Resource(
                    {
                        "service.name": config.service_name,
                        "deployment.environment": config.environment,
                    }
                )
            )
        )
        if config.export_mode == "otlp":
            signals = [
                name
                for name, provider in (
                    ("metrics", meter_provider),
                    ("traces", tracer_provider),
                    ("logs", logger_provider),
                )
                if provider is None
            ]
            for signal in signals:
                if not (
                    os.getenv(f"OTEL_EXPORTER_OTLP_{signal.upper()}_ENDPOINT")
                    or os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT")
                ):
                    raise ValueError(
                        "Enable Databricks Apps telemetry before using OTLP export mode"
                    )
                protocol = os.getenv(
                    f"OTEL_EXPORTER_OTLP_{signal.upper()}_PROTOCOL",
                    os.getenv("OTEL_EXPORTER_OTLP_PROTOCOL", "grpc"),
                )
                if protocol not in {"grpc", "http/protobuf"}:
                    raise ValueError("Only OTLP grpc and http/protobuf protocols are supported")
        if meter_provider is None:
            readers = []
            if config.export_mode != "none":
                exporter = (
                    _exporter("metrics")
                    if config.export_mode == "otlp"
                    else ConsoleMetricExporter()
                )
                readers.append(
                    PeriodicExportingMetricReader(
                        exporter, export_interval_millis=config.export_interval_ms
                    )
                )
            meter_provider = MeterProvider(
                resource=resource,
                metric_readers=readers,
                shutdown_on_exit=False,
                views=[
                    View(instrument_name="app.process.*", aggregation_cardinality_limit=1024),
                    *(
                        View(
                            instrument_name=name,
                            aggregation=ExplicitBucketHistogramAggregation(
                                boundaries=(
                                    0.005,
                                    0.01,
                                    0.025,
                                    0.05,
                                    0.1,
                                    0.25,
                                    0.5,
                                    1,
                                    2.5,
                                    5,
                                    10,
                                    30,
                                    60,
                                    300,
                                )
                            ),
                        )
                        for name in ("app.http.duration", "app.dependency.duration")
                    ),
                ],
            )
            self._owned.append(meter_provider)
        if tracer_provider is None:
            tracer_provider = TracerProvider(
                resource=resource, sampler=ALWAYS_ON, shutdown_on_exit=False
            )
            if config.export_mode != "none":
                exporter = (
                    _exporter("traces") if config.export_mode == "otlp" else ConsoleSpanExporter()
                )
                tracer_provider.add_span_processor(BatchSpanProcessor(exporter))
            self._owned.append(tracer_provider)
        if logger_provider is None:
            logger_provider = LoggerProvider(resource=resource, shutdown_on_exit=False)
            if config.export_mode != "none":
                exporter = (
                    _exporter("logs")
                    if config.export_mode == "otlp"
                    else ConsoleLogRecordExporter()
                )
                logger_provider.add_log_record_processor(BatchLogRecordProcessor(exporter))
            self._owned.append(logger_provider)
        self.meter_provider = meter_provider
        self.tracer_provider = tracer_provider
        self.logger_provider = logger_provider
        self.meter = meter_provider.get_meter("app_telemetry", __version__)
        self.tracer = tracer_provider.get_tracer("app_telemetry", __version__)
        self.logger = logger_provider.get_logger("app_telemetry", __version__)
        self.requests = self.meter.create_counter("app.http.requests", unit="{request}")
        self.duration = self.meter.create_histogram("app.http.duration", unit="s")
        self.in_flight = self.meter.create_up_down_counter(
            "app.http.active_requests", unit="{request}"
        )
        self.dependency_duration = self.meter.create_histogram("app.dependency.duration", unit="s")
        self.browser_count = self.meter.create_counter("app.ui.events", unit="{event}")
        self.browser_duration = self.meter.create_histogram("app.ui.duration", unit="ms")
        self._definitions = {definition.name: definition for definition in config.custom_metrics}
        self._instruments = {}
        for definition in config.custom_metrics:
            factory = getattr(self.meter, f"create_{definition.kind}")
            self._instruments[definition.name] = factory(definition.name, unit=definition.unit)
        self._started = False
        self._closed = False
        self._sampler = None
        self._lock = threading.Lock()
        self._users_lock = threading.Lock()
        self._users: dict[str, int] = {}
        self.meter.create_observable_gauge(
            "app.http.active_users", [self._active_users], unit="{user}"
        )

    def _active_users(self, options):
        from opentelemetry.metrics import Observation

        with self._users_lock:
            return [Observation(len(self._users))]

    def request_started(self, attributes: dict) -> None:
        self.in_flight.add(1, attributes)
        user_key = (current_user.get() or {}).get("enduser.key")
        if user_key:
            with self._users_lock:
                self._users[user_key] = self._users.get(user_key, 0) + 1

    def request_finished(self, attributes: dict) -> None:
        self.in_flight.add(-1, attributes)
        user_key = (current_user.get() or {}).get("enduser.key")
        if user_key:
            with self._users_lock:
                count = self._users.get(user_key, 0) - 1
                if count <= 0:
                    self._users.pop(user_key, None)
                else:
                    self._users[user_key] = count

    def start(self) -> None:
        with self._lock:
            if self._closed:
                raise RuntimeError("A closed telemetry instance cannot be restarted")
            if self._started:
                return
            if self.config.collect_resources:
                from .collectors import register

                self._sampler = register(self.meter, self.config)
            self._started = True
            self._emit("app.start", {"event.name": "app.lifecycle", "lifecycle.event": "start"})

    def shutdown(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            if self._sampler:
                self._sampler.stop()
            if self._started:
                self._emit("app.stop", {"event.name": "app.lifecycle", "lifecycle.event": "stop"})
            for provider in self._owned:
                try:
                    provider.force_flush(timeout_millis=2000)
                except Exception:
                    pass
                try:
                    provider.shutdown()
                except Exception:
                    pass

    def _emit(self, body: str, attributes: dict, *, error: bool = False) -> None:
        self.logger.emit(
            LogRecord(
                timestamp=time.time_ns(),
                context=context.get_current(),
                body=body,
                severity_number=SeverityNumber.ERROR if error else SeverityNumber.INFO,
                severity_text="ERROR" if error else "INFO",
                attributes={**(current_user.get() or {}), **attributes},
            )
        )

    def event(self, name: str, *, feature: str, ok: bool = True) -> None:
        if (
            name not in self.config.event_names
            or feature not in self.config.features
            or type(ok) is not bool
        ):
            raise ValueError(
                "Event and feature must be configured identifiers, with a boolean outcome"
            )
        self._emit(name, {"event.name": name, "app.feature": feature, "app.ok": ok}, error=not ok)

    def record(self, name: str, value: float, **dimensions: str) -> None:
        definition = self._definitions.get(name)
        if definition is None:
            raise ValueError("Metric must be declared in custom_metrics")
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            or value < 0
        ):
            raise ValueError("Metric values must be finite nonnegative numbers")
        if set(dimensions) != set(definition.dimensions) or any(
            dimensions[key] not in values for key, values in definition.dimensions.items()
        ):
            raise ValueError("Metric dimensions must exactly match the configured allowlists")
        instrument = self._instruments[name]
        getattr(
            instrument, {"counter": "add", "histogram": "record", "gauge": "set"}[definition.kind]
        )(value, dimensions)

    @contextmanager
    def dependency(self, dependency: str, operation: str = "call") -> Iterator[trace.Span]:
        if dependency not in DEPENDENCIES or operation not in self.config.dependency_operations:
            raise ValueError("Use a declared dependency and operation, never URLs, SQL or prompts")
        attributes = {"app.dependency": dependency, "app.operation": operation}
        started = time.perf_counter()
        ok = False
        with self.tracer.start_as_current_span(
            f"{dependency}.{operation}",
            kind=SpanKind.CLIENT,
            attributes=attributes,
            record_exception=False,
            set_status_on_exception=False,
        ) as span:
            try:
                yield span
                ok = True
            except BaseException:
                span.set_status(StatusCode.ERROR)
                raise
            finally:
                span.set_attribute("app.ok", ok)
                self.dependency_duration.record(
                    time.perf_counter() - started, {**attributes, "app.ok": ok}
                )
