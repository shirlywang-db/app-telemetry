"""Strict numeric-only browser events converted to OTel spans and metrics."""

import math
import re
import time

from opentelemetry.trace import SpanKind, get_current_span
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

from .context import current_user

TRACEPARENT = re.compile(r"^00-[0-9a-f]{32}-[0-9a-f]{16}-0[01]$")


def accept_browser_events(telemetry, payload: object) -> int:
    if not isinstance(payload, dict) or set(payload) != {"events"}:
        raise ValueError("Expected an events batch")
    events = payload["events"]
    if not isinstance(events, list) or not 1 <= len(events) <= 20:
        raise ValueError("Expected 1-20 events")
    for event in events:
        if not isinstance(event, dict) or set(event) - {
            "name",
            "page",
            "duration_ms",
            "ok",
            "traceparent",
        }:
            raise ValueError("Unknown event field")
        if (
            event.get("name") not in telemetry.config.browser_events
            or event.get("page") not in telemetry.config.browser_pages
        ):
            raise ValueError("Unknown event or page")
        duration = event.get("duration_ms", 0)
        if (
            isinstance(duration, bool)
            or not isinstance(duration, (int, float))
            or not math.isfinite(duration)
            or not 0 <= duration <= 300_000
        ):
            raise ValueError("Invalid duration")
        if type(event.get("ok", True)) is not bool:
            raise ValueError("Invalid outcome")
        parent = event.get("traceparent")
        if parent is not None and (
            not isinstance(parent, str)
            or not TRACEPARENT.fullmatch(parent)
            or not get_current_span(
                TraceContextTextMapPropagator().extract({"traceparent": parent})
            )
            .get_span_context()
            .is_valid
        ):
            raise ValueError("Invalid trace context")
    for event in events:
        duration = event.get("duration_ms", 0)
        dimensions = {
            "ui.event": event["name"],
            "ui.page": event["page"],
            "ui.ok": event.get("ok", True),
        }
        attributes = {**dimensions, **(current_user.get() or {}), "app.duration_ms": duration}
        parent = (
            TraceContextTextMapPropagator().extract({"traceparent": event["traceparent"]})
            if event.get("traceparent")
            else None
        )
        ended = time.time_ns()
        span = telemetry.tracer.start_span(
            f"ui.{event['name']}",
            context=parent,
            kind=SpanKind.INTERNAL,
            attributes=attributes,
            start_time=ended - int(duration * 1_000_000),
        )
        span.end(end_time=ended)
        telemetry.browser_count.add(1, dimensions)
        if "duration_ms" in event:
            telemetry.browser_duration.record(duration, dimensions)
    return len(events)
