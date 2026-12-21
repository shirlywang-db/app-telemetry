# Databricks native capability and planning brief

**As of December 11, 2026.** Official pages fetched and reviewed on that date; cloud/region,
workspace entitlements and release status must be reconfirmed before deployment. The Apps
telemetry page was last updated November 16, 2026; the Zerobus OTLP overview November 18, 2026.

## Build versus native

| Area | Verified native behavior | Package / platform-team responsibility |
| --- | --- | --- |
| Durable telemetry sink | Apps telemetry persists logs, traces and metrics to managed UC Delta tables in the same region [1] | Configure destination schema, permissions and retention; no SQL-insert exporter needed |
| Automatic logs and usage events | After enabling/redeploying, Apps populates `otel_logs`, including system logs and events such as sign-in/direct API access [1] | Does not imply every interaction has readable identity or a business feature |
| Custom request traces and metrics | `otel_spans` and `otel_metrics` need SDK/auto-instrumentation; not populated merely by configuring a destination [1] | Litestar plugin, business counters/histograms/gauges, client relay and dependency wrappers |
| Sampling | Docs warn default parent-based sampling follows an incoming unsampled flag; example config uses `always_on` [1] | This runtime uses an owned `ALWAYS_ON` sampler to keep request analytics complete, subject to export loss/cost |
| SDK endpoint configuration | Apps injects collector endpoint/protocol/resource and batching environment variables [1,2] | Preserve platform-provided OTLP endpoint; do not send browser traffic/credentials to it |
| Host resource examples | Docs show system-metrics instrumentation for CPU/memory [1] | A host/node number is not proof of app-container capacity; use validated cgroup scope and label nominal limits explicitly |
| General-purpose direct OTLP ingestion | Zerobus Ingest supports traces, logs and all five OTLP metric types over gRPC or HTTP/Protobuf [3] | Useful outside Apps; separate exporters, credentials, exact table schemas, lifecycle and operational controls |
| Direct-ingest table semantics | Per-request table header, pre-created compatible managed tables, partial-success rejection and numeric limitations [3,4] | Direct Zerobus is not a drop-in replacement for native Apps table/view contracts |
| System tables | Account/platform `system.*` tables describe their documented platform domains [5] | They are not automatically the application's custom usage/feature metric tables |
| Full jobs observability | No source reviewed promises automatic collection of every classic/serverless job log into Apps tables | Separate job instrumentation/log-delivery design, authenticated exporters, run correlation and validation |
| Crash reason and restart causality | No reviewed source guarantees full timestamped crash reasons in the requested analytics contract | External status checks, deployment correlation and cautious “unknown/telemetry gap” reporting |

### Native Apps path used by this package

```text
React bounded events ──same-origin authenticated POST──> Litestar relay
Litestar requests + explicit custom/dependency events + cgroup/process samples
    └── OpenTelemetry SDK (owned providers; gRPC or HTTP/Protobuf)
        └── Databricks-managed local Apps collector
            └── Model-Space UC otel_logs / otel_metrics / otel_spans
                └── governed views → SQL / AI/BI dashboards / alerts
```

Databricks can create the native Apps target tables when configured with appropriate grants [1].
**Direct Zerobus OTLP does not create tables** [3]. Do not transfer one path's prerequisites or
schema assumptions to the other. The SQL in this repo deliberately targets the native Apps
schema used in the reference demo (`time`, `service_name`, `resource.attributes`, `gauge`, `sum`),
not an arbitrary external collector table. Validate with `DESCRIBE TABLE` before creating views.

The AWS Apps page lists supported regions explicitly [1]. Do not assume Azure/GCP parity from
that list; use the corresponding cloud documentation and the target workspace. No custom
collector, direct Zerobus OAuth exporter, SQL write loop or Lakebase database is needed for
the selected **Apps-native** path. This reduces maintenance rather than rebuilding the sink.

## What might become native: plan without inventing commitments

No reliable forward availability date was established for automatic React feature analytics,
full container/process limits, crash reasons, or complete app-triggered job-log delivery.
Ask the Apps product team to confirm per-cloud/region availability and overlap at pilot kickoff.
Do not delay needed app-specific semantics for an unverified roadmap date.

Migration seams:

1. Keep standard OTLP and native UC destinations; avoid a bespoke ingestion protocol.
2. Treat `app.*` metrics/view contracts as the app-owned layer. If a native signal becomes
   equivalent, validate cardinality, identity, schema, sampling and freshness before replacing it.
3. Feature/user semantics and payload privacy remain app responsibilities even if more health
   metrics become automatic. Disable duplicate collectors and inbound ASGI instrumentation.
4. Separate native platform logs from package-controlled events; never promise retroactive user
   enrichment or redaction of arbitrary stdout.
5. Review cost, retention and region support on each upgrade. Delivery is best effort, not an
   audit/billing-grade event ledger.

## Primary public sources

1. [Configure telemetry for Databricks Apps](https://docs.databricks.com/aws/en/dev-tools/databricks-apps/observability)
2. [Databricks Apps environment variables](https://docs.databricks.com/aws/en/dev-tools/databricks-apps/system-env)
3. [Ingest OpenTelemetry data with Zerobus Ingest](https://docs.databricks.com/aws/en/ingestion/opentelemetry/)
4. [OpenTelemetry table reference](https://docs.databricks.com/aws/en/ingestion/opentelemetry/table-reference)
5. [System tables reference](https://docs.databricks.com/aws/en/admin/system-tables/)
6. [Litestar OpenTelemetry integration](https://docs.litestar.dev/latest/usage/metrics/opentelemetry.html)
7. [OpenTelemetry Python metrics](https://opentelemetry.io/docs/languages/python/instrumentation/#metrics)
8. [OTel URL privacy semantic conventions](https://opentelemetry.io/docs/specs/semconv/url/)

The explicit Litestar plugin here uses normal framework middleware/lifecycle APIs rather than
the generic auto-instrumentation plugin in [6], to avoid capturing raw request URLs, exception
messages or arbitrary headers in the first place.
