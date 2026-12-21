# Integration and deployment guide

This repository contains deployment templates and no customer resources or credentials. The following commands
that create/update resources or execute DDL are **operator-run rollout steps**, not completed work.
Use the requirements checklist before production. Sources and platform limitations are in
`platform-research.md`.

## 1. Build and local development

```sh
uv sync --all-extras --locked
uv run pytest
uv build
cd packages/react
npm ci
npm test
npm pack
```

Python wheel: `dist/app_telemetry-0.3.0-py3-none-any.whl`.
React tarball: `packages/react/app-telemetry-react-0.2.0.tgz`.
Install the wheel with the `litestar` extra in an existing backend, and install the tarball or
publish to an **approved internal registry**. Registry publication is not configured or performed.

Run the example from the repository root:

```sh
uv run uvicorn examples.litestar_app.app:app --no-access-log --port 8000
curl http://localhost:8000/api/example
curl -X POST http://localhost:8000/api/review
```

The example defaults to console telemetry and untrusted identity. The browser relay intentionally
returns 401 until an authenticated trusted proxy supplies identity. Do not enable header trust on
a publicly exposed local server. Use the in-memory tests to exercise identity locally. This is a
backend example and a React integration snippet, not a bundled frontend build/static-file server.

## 2. Configure native Databricks Apps telemetry

Choose an existing supported-cloud/region workspace, an approved Model Space catalog, and a
dedicated observability schema. Define the service/app name, environment, support and analytics
groups, and retention policy. Native telemetry tables must be managed Delta tables in the
workspace's region.

The simplest first rollout is the Apps UI: app **Settings → App telemetry configuration → Add**,
select the destination, save, then redeploy. Databricks creates the native tables when the
required privileges are available, or appends to compatible existing tables.

Equivalent destination configuration for an existing app (operator review required):

```sh
databricks apps update YOUR_APP --json '{
  "telemetry_export_destinations": [{"unity_catalog": {
    "logs_table": "YOUR_CATALOG.observability.otel_logs",
    "metrics_table": "YOUR_CATALOG.observability.otel_metrics",
    "traces_table": "YOUR_CATALOG.observability.otel_spans"
  }}]
}' --profile YOUR_PROFILE
```

For an app service principal writing to existing tables, scope permissions to `USE CATALOG`,
`USE SCHEMA`, and `SELECT`/`MODIFY` on the three tables, as documented. Creation also needs
`CREATE TABLE` and the applicable catalog/schema management or service-principal privileges.
Follow the exact current prerequisites in the official Apps telemetry guide. Do not use the
documented broad “all account users” alternative for customer telemetry. No grants are automated
here; inherited access needs explicit review.

Databricks injects `OTEL_EXPORTER_OTLP_ENDPOINT`, `OTEL_EXPORTER_OTLP_PROTOCOL`,
`OTEL_SERVICE_NAME`, `OTEL_RESOURCE_ATTRIBUTES` and batch settings after enabling telemetry.
The runtime honors those settings; **do not replace them with a direct Zerobus URL**. SDKs and
collectors run in the backend only. Do not add `opentelemetry-instrument` around this example:
the plugin already creates request telemetry, and duplicate auto-instrumentation may leak URLs.

## 3. Runtime configuration

| Variable | Meaning |
| --- | --- |
| `APP_TELEMETRY_EXPORT_MODE` | `otlp` in Apps; `console` locally; `none` for externally injected/test providers |
| `APP_TELEMETRY_ENVIRONMENT` | Approved static environment such as `model`, `proof` or `serve` |
| `APP_TELEMETRY_TRUST_PROXY_HEADERS` | Explicitly `true` only behind verified Apps ingress |
| `APP_TELEMETRY_USER_HASH_KEY` | Secret of at least 32 bytes for HMAC pseudonyms, scoped to Model Space |
| `APP_TELEMETRY_BROWSER_ORIGINS` | Comma-separated exact browser origins, no path/trailing slash; default empty denies relay |
| `OTEL_METRIC_EXPORT_INTERVAL` | 1000–60000 ms; default 30000 |
| `APP_TELEMETRY_SAMPLE_SECONDS` | 0.5–60 seconds; default 5 |
| `APP_TELEMETRY_APP_VCPUS` | Optional verified nominal core limit, only used if cgroup quota is unavailable |
| `APP_TELEMETRY_APP_MEMORY_BYTES` | Optional verified nominal memory limit, only used if cgroup limit is unavailable |

Supply a 32-byte-or-longer approved secret through an Apps secret resource, not literal YAML.
The reference `app.yaml` binds `APP_TELEMETRY_USER_HASH_KEY` to the `telemetry-user-hash-key` resource.
Set the real browser origin; neither wildcards nor credentials are allowed. Use matching backend
`browser_pages`, `browser_events` and client configuration. Default page list is only `home`;
the example adds `review` explicitly. `TelemetryConfig.from_env()` also accepts code overrides
for finite feature/event/custom-metric definitions. No custom metric registry is auto-created.

The framework integration uses a startup hook to wrap the app's **outer ASGI handler**, so
router-level 404/405 responses are included. It does not patch `Litestar.__init__`. Run the
ASGI lifespan (Uvicorn default); do not disable lifespan and expect plugin startup/shutdown.
Create one runtime per worker after forking. Excluded health routes and the relay have no
inbound server span so health checks/telemetry do not inflate adoption figures.

## 4. Assemble the example (optional)

```sh
uv build
uv run python scripts/stage_app.py
```

This creates `build/app` with `app.py`, `app.yaml`, `requirements.txt` and the wheel. It refuses to
overwrite a nonempty directory. Edit the staged `app.yaml` origin and review its secret binding.
The root `databricks.yml` bundle points to this staged directory; fill the required
variables. The process runs `uvicorn app:app` and honors the injected `UVICORN_PORT`.

An operator can review `databricks bundle validate` from the repository root with the selected profile
and variables before any deployment. The template does not create a catalog, schema or secret;
it declares only an app pointing to existing approved destinations and a secret resource.
Validate current CLI schema compatibility and actual entitlements. Do not deploy the entire
repository or rely on a gitignored `dist/` directory being uploaded automatically.

## 5. Verify and create analytics views

After an operator redeploys and generates synthetic activity:

```sql
DESCRIBE TABLE YOUR_CATALOG.observability.otel_metrics;
DESCRIBE TABLE YOUR_CATALOG.observability.otel_spans;
SELECT time, service_name, name
FROM YOUR_CATALOG.observability.otel_metrics
WHERE name LIKE 'app.%' ORDER BY time DESC LIMIT 20;
```

Confirm native Apps schemas match the SQL templates. Render locally, inspect, then execute
only under the approved view owner:

```sh
uv run python scripts/render_sql.py --catalog YOUR_CATALOG_LOWERCASE \
  --schema observability --support-group YOUR_SUPPORT_GROUP --output /tmp/app-views.sql
```

`--prefix pilot_` selects `pilot_otel_*`; omit it for default names. Names must be valid
lowercase identifiers. The renderer does not connect to Databricks. The SQL has comments on
views/columns and **no GRANT statements**. After review, grant only aggregate views to ordinary
analytics consumers; keep raw tables and interaction/log details with owners/support. Supply
necessary `EXECUTE` on the masking function according to the platform's reviewed grant model.
Do not give schema-wide inherited SELECT to the analytics group.

Create AI/BI pages for Usage, Performance, Compute, Dependencies, Logs, Availability and Coverage,
following Yash's dashboard pattern. His original dashboard's scope filters and hard-coded schema
do not match this derivative unchanged. Use query filters for keyword log search; the optional
demo full-text index is not a prerequisite or provisioned by this package.

## 6. Dependencies and triggered jobs

```python
with telemetry.dependency("sql-warehouse", "lookup"):
    result = warehouse_lookup()

with telemetry.dependency("lakebase", "query"):
    result = lakebase_query()
```

Wrap LLM/model calls and job submission/wait separately with declared operations if you need
both durations. The wrapper works across `await` in an async function; do not move blocking
database/network work onto the event loop solely for instrumentation. No SQL, prompts or raw
dependency URL is recorded. Trace propagation/OBO authorization remain application concerns.

`jobs.job_parameters()` returns W3C trace context and the current HMAC user key, when available,
not an access token or email. Pass approved parameters to a job, then use `jobs.job_context(...)`
around job work and safe events. Job names must be static, run IDs numeric. A job runtime needs
its **own** authenticated OTLP exporter/collector; it cannot reach an app's localhost collector.
Do not copy `DATABRICKS_CLIENT_SECRET` or user access tokens into job parameters. This helper
does not capture all driver/executor/platform logs and does not make readable identity automatic;
support can correlate the parent app trace. Classic and serverless job delivery remain a pilot
workstream. Direct Zerobus OTLP has a separate table contract; do not assume these views match it.

## 7. Operational rollout

Measure native-table freshness, loss, total CPU/memory overhead and series cardinality. Add an
external app-status/heartbeat monitor, ingestion freshness alerts, agreed retention and a cost
budget. Apply trusted ingress rate limits to browser telemetry. A heartbeat gap is a candidate
telemetry outage or stop, not an OOM diagnosis. See the full pilot exit criteria in
`requirements.md` and the privacy boundaries in `security.md`.
