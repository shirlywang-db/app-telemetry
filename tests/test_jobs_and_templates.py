import pytest

from app_telemetry.context import current_user
from app_telemetry.jobs import job_context, job_parameters
from app_telemetry.resource import worker_instance_id
from scripts.render_sql import render


def test_job_correlation_without_tokens_or_readable_identity(runtime):
    telemetry, spans, logs, _ = runtime
    with telemetry.tracer.start_as_current_span("app-request"):
        parameters = job_parameters()
    assert set(parameters) == {"traceparent"}
    with job_context(
        telemetry,
        job_name="daily-review",
        run_id="123",
        traceparent=parameters["traceparent"],
        user_key="a" * 64,
    ):
        assert current_user.get() == {"enduser.key": "a" * 64}
    assert current_user.get() is None
    parent, child = spans.get_finished_spans()
    assert child.context.trace_id == parent.context.trace_id
    assert child.attributes["job.run.id"] == "123"
    records = [entry.log_record for entry in logs.get_finished_logs()]
    assert [record.body for record in records] == ["job.start", "job.stop"]
    assert records[0].trace_id == child.context.trace_id


def test_sql_renderer_rejects_unsafe_parameters():
    sql = render(
        catalog="app_model", schema="observability", prefix="pilot_", support_group="app-support"
    )
    assert "__CATALOG__" not in sql
    assert "`app_model`.`observability`.pilot_otel_spans" in sql
    assert "yash_balar" not in sql
    for key, value in (
        ("catalog", "bad;DROP"),
        ("schema", "a.b"),
        ("prefix", "invalid"),
        ("support_group", "x' OR true"),
    ):
        arguments = dict(
            catalog="app", schema="observability", prefix="", support_group="app-support"
        )
        arguments[key] = value
        with pytest.raises(ValueError):
            render(**arguments)


def test_worker_ids_change_after_fork_identity():
    assert worker_instance_id(1) == worker_instance_id(1)
    assert worker_instance_id(1) != worker_instance_id(2)
