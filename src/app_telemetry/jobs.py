"""Opt-in trace correlation, not automatic job-driver-log collection."""

import re
from contextlib import contextmanager

from opentelemetry import trace
from opentelemetry.trace import SpanKind, StatusCode
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

from .config import label
from .context import current_user


def job_parameters() -> dict[str, str]:
    carrier = {}
    TraceContextTextMapPropagator().inject(carrier)
    user_key = (current_user.get() or {}).get("enduser.key")
    if user_key:
        carrier["app_user_key"] = user_key
    return carrier


@contextmanager
def job_context(telemetry, *, job_name: str, run_id: str, traceparent: str, user_key: str = ""):
    label(job_name)
    if not re.fullmatch(r"[0-9]{1,30}", run_id):
        raise ValueError("Run ID must be numeric")
    parent = TraceContextTextMapPropagator().extract({"traceparent": traceparent})
    if not trace.get_current_span(parent).get_span_context().is_valid:
        raise ValueError("Valid parent trace context required")
    if user_key and not re.fullmatch(r"[0-9a-f]{64}", user_key):
        raise ValueError("Invalid pseudonymous user key")
    attributes = {"job.name": job_name, "job.run.id": run_id}
    token = current_user.set({"enduser.key": user_key} if user_key else {})
    try:
        with telemetry.tracer.start_as_current_span(
            "job.run",
            context=parent,
            kind=SpanKind.CONSUMER,
            attributes=attributes,
            record_exception=False,
            set_status_on_exception=False,
        ) as span:
            telemetry._emit("job.start", {**attributes, "event.name": "job.start"})
            try:
                yield span
            except BaseException:
                span.set_status(StatusCode.ERROR)
                telemetry._emit(
                    "job.failed", {**attributes, "event.name": "job.failed"}, error=True
                )
                raise
            else:
                telemetry._emit("job.stop", {**attributes, "event.name": "job.stop"})
    finally:
        current_user.reset(token)
