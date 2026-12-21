# App telemetry

Add YAML-configured usage metrics, request traces, resource measurements, and structured events to a React + Python/Litestar Databricks App. The Python wheel emits OpenTelemetry to the native Databricks Apps collector; Unity Catalog stores and governs the resulting tables.

Choose a path:

- **[Run the reference demo](#run-the-reference-demo):** deploy one React + Litestar app, ask a treaty question through a real Claude Agent SDK tool loop, and inspect its telemetry.
- **[Integrate an existing app](#integrate-an-existing-app):** install the wheel, add `telemetry.yaml`, register the plugin, and optionally add browser events and dependency spans.

This is a reference implementation, not a Databricks-supported product. See [attribution](NOTICE.md).

## Run the reference demo

The demo serves React from Litestar. Claude uses FastMCP tools to query synthetic treaty records through a SQL warehouse, then a second model reviews the answer. You deploy **one app**; no separate frontend service or collector is needed.

### 1. Check prerequisites and clone

You need Python 3.11+, [uv](https://docs.astral.sh/uv/), Node.js 22.12+, npm, and a current [Databricks CLI](https://docs.databricks.com/aws/en/dev-tools/cli/). Your workspace must support Databricks Apps and native Apps telemetry, with Unity Catalog, a SQL warehouse, and access to the two configured Claude serving endpoints. Package downloads must be available to the local build and Databricks app build environments.

Your operator account needs permission to create/configure the app, its dedicated schema and secret scope, and resource grants. Demo users need access to the warehouse and synthetic treaty table because SQL runs on their behalf.

```sh
git clone https://github.com/shirlywang-db/app-telemetry.git
cd app-telemetry
uv sync --all-extras --locked
databricks auth login --host https://YOUR_WORKSPACE.cloud.databricks.com --profile telemetry-demo
```

Repository access is required while the repository is private. Use your workspace's approved package mirror if public package downloads are restricted.

### 2. Build the wheel and frontend

From the repository root:

```sh
uv build
cd demo/apps/ui
npm ci
npm run build
cd ../../..
mkdir -p demo/apps/agent/vendor demo/apps/agent/static
cp dist/app_telemetry-0.3.0-py3-none-any.whl demo/apps/agent/vendor/
cp -R demo/apps/ui/dist/. demo/apps/agent/static/
```

The `agent` directory now contains the wheel and compiled frontend required by deployment. These generated files are excluded from Git; build them before uploading the app.

### 3. Set your workspace configuration

Edit these files before deployment. `YOUR_*` values are placeholders, not defaults that will work unchanged.

| File | What to configure |
| --- | --- |
| [demo/databricks.yml](demo/databricks.yml) | Workspace host, SQL warehouse ID, existing catalog, dedicated schema, secret scope, and agent/reviewer endpoint names. The default app name is `app-treatybot-agent`; use a different name if it is already taken. |
| [demo/apps/agent/app.yaml](demo/apps/agent/app.yaml) | Set `TREATY_TABLE` to the same catalog/schema as the synthetic SQL. Set the exact browser origin after obtaining the app URL in step 5. `OBSERVABILITY_DASHBOARD_URL` may stay empty. |
| [demo/sql/setup_treaties.sql](demo/sql/setup_treaties.sql) | Replace `YOUR_CATALOG.observability` with your dedicated demo catalog/schema. |

The bundle currently names `databricks-claude-sonnet-5-5` and `databricks-claude-haiku-5-5`. Confirm their availability in your workspace and change them if needed. The agent endpoint must support the Claude Agent SDK's Anthropic-compatible serving path and tool use.

Do not change the resource aliases such as `agent-model` or `sql-warehouse` independently of their `valueFrom` references in `app.yaml`.

### 4. Create the demo data and identity secret

In the workspace SQL editor, run the following with your real catalog/schema:

```sql
CREATE SCHEMA IF NOT EXISTS YOUR_CATALOG.observability;
```

Then open [demo/sql/setup_treaties.sql](demo/sql/setup_treaties.sql) in the SQL editor and execute the configured file. It creates ten synthetic treaties and **overwrites the demo treaty table**, so use a dedicated schema.

Create the secret scope named in the bundle, then generate and store a fresh pseudonymization key without putting it in a file or command argument:

```sh
databricks secrets create-scope YOUR_SECRET_SCOPE --profile telemetry-demo
openssl rand -hex 32 | databricks secrets put-secret YOUR_SECRET_SCOPE user-hash-key --profile telemetry-demo
```

If the approved scope/key already exists, reuse it instead of regenerating it: changing the key changes user pseudonyms. The app receives it through the `telemetry-user-hash-key` secret resource.

### 5. Create the app resources and grant access

```sh
cd demo
databricks bundle validate --profile telemetry-demo
databricks bundle deploy --profile telemetry-demo
databricks apps get app-treatybot-agent --profile telemetry-demo --output json
```

Use your chosen app name throughout if you changed it. From the last command, copy:

- `url`: set `APP_TELEMETRY_BROWSER_ORIGIN` in `demo/apps/agent/app.yaml` to this exact origin, without a trailing slash.
- `service_principal_client_id`: substitute it for `APP_SERVICE_PRINCIPAL_CLIENT_ID` in the grants below.

Have the catalog/schema owner run these grants for the dedicated demo schema:

```sql
GRANT USE CATALOG ON CATALOG YOUR_CATALOG TO `APP_SERVICE_PRINCIPAL_CLIENT_ID`;
GRANT USE SCHEMA, CREATE TABLE, SELECT, MODIFY
  ON SCHEMA YOUR_CATALOG.observability TO `APP_SERVICE_PRINCIPAL_CLIENT_ID`;
```

These schema-wide grants simplify the isolated demo. For an existing production app, use reviewed, narrower table grants where possible. The operator configuring native telemetry also needs the platform's destination-creation permissions. See [deployment and permissions](docs/deployment.md#2-configure-native-databricks-apps-telemetry).

The bundle binds the warehouse, model endpoints and secret with the requested app permissions. Confirm the bindings in the Apps UI. Give demo users `USE CATALOG`, `USE SCHEMA`, `SELECT` on the synthetic treaty table, and `CAN USE` on the warehouse through your normal access process. Keep raw telemetry access restricted to the operator/support audience.

### 6. Upload the final configuration and start the app

Still in `demo/`, upload the origin change, start compute, and activate the source:

```sh
databricks bundle deploy --profile telemetry-demo
databricks apps start app-treatybot-agent --profile telemetry-demo
databricks apps deploy app-treatybot-agent \
  --source-code-path /Workspace/Users/YOUR_USER/.bundle/app-treatybot-observability/dev/files/apps/agent \
  --profile telemetry-demo
```

Replace `YOUR_USER` with the actual workspace user. `databricks bundle validate` prints the bundle workspace path; use that path plus `/files/apps/agent` if it differs from the example. If compute is already running, skip `apps start`. Wait for compute to be active before deploying.

`bundle deploy` uploads files and configures resources; `apps deploy` builds the Python environment and activates the app. Both are needed in this workflow. Check progress or package/startup errors with:

```sh
databricks apps get app-treatybot-agent --profile telemetry-demo --output json
databricks apps logs app-treatybot-agent --profile telemetry-demo --tail-lines 100
```

Expect active compute and a successful deployment. Native Apps telemetry creates its configured UC tables when destination permissions allow. Keep the injected `OTEL_*` collector settings; no custom collector URL is required.

### 7. Open the app and run the scenario

Open the `url` from `apps get` and authorize the app's requested access when prompted.

1. Start on **Demo overview** and walk through the functional and nonfunctional requirements.
2. Open **Treaty Assistant** and ask: **“What are the retention and limit for treaty T-102? Cite the treaty ID.”**
3. Expect **USD 1,000,000 retention**, **USD 20,000,000 limit**, `lookup_treaty` in the tool list, and a reviewer verdict. The model may vary its wording or verdict; investigate unexpected answers rather than assuming a fixed response.
4. Copy the returned **Trace ID**.
5. Optionally open **Observability** and trigger the bounded CPU pulse and controlled error. The error is intentional; the app should remain available.

The example enables these controls through `TREATYBOT_DEMO_ENDPOINTS=1`. Set it to `0` and redeploy outside demonstrations. Dashboard links remain unavailable until you supply your own dashboard URL; a dashboard is not provisioned by this template.

### 8. Verify what reached Unity Catalog

In the SQL editor, substitute your catalog/schema and copied trace ID:

```sql
SELECT time, name, trace_id, span_id, parent_span_id
FROM YOUR_CATALOG.observability.otel_spans
WHERE trace_id = 'PASTE_TRACE_ID'
ORDER BY start_time_unix_nano;
```

Expect `POST /api/ask`, `llm.generate`, `sql-warehouse.query`, and `model-serving.generate` under the same trace. A browser event such as `ui.ask_question` can share it too. The SQL span times the wrapped API call; it is not a warehouse execution-plan breakdown.

Check metrics and structured events:

```sql
SELECT time, name, metric_type, gauge.value AS gauge_value, sum.value AS counter_value
FROM YOUR_CATALOG.observability.otel_metrics
WHERE service_name = 'app-treatybot-agent' AND name LIKE 'app.%'
ORDER BY time DESC LIMIT 50;

SELECT time, body, trace_id
FROM YOUR_CATALOG.observability.otel_logs
WHERE trace_id = 'PASTE_TRACE_ID'
ORDER BY time;
```

Look for `app.custom.treaty.questions`, `app.http.requests`, resource measurements such as `app.container.cpu.usage`, and `feature.completed` events for the request and review. The demo samples resources every two seconds and exports metrics every ten seconds; ingestion adds delay. These are not end-to-end freshness guarantees. Counter points are cumulative per series: do not sum raw snapshots as event totals.

For adoption, latency and dependency analytics, render the [SQL views](sql/views.sql) using [scripts/render_sql.py](scripts/render_sql.py), review/execute them, and build your own AI/BI dashboard. Instructions and access boundaries are in the [deployment guide](docs/deployment.md#5-verify-and-create-analytics-views).

## Integrate an existing app

You can use the wheel without the treaty demo, Claude SDK, or demo SQL data.

### 1. Install the Python wheel in your backend

Build the wheel in this repository:

```sh
uv build
```

Copy `dist/app_telemetry-0.3.0-py3-none-any.whl` into your application's `vendor/` directory. For a `requirements.txt` deployment, add:

```text
./vendor/app_telemetry-0.3.0-py3-none-any.whl[litestar]
```

For a uv-managed application, run this from its backend directory:

```sh
uv add './vendor/app_telemetry-0.3.0-py3-none-any.whl[litestar]'
```

Ensure your deployment uploads the wheel and the YAML file below. Nothing is published to PyPI by this repository.

### 2. Add telemetry.yaml next to your Python entry point

Start with this example, changing `/api/review` to an actual **method and route template** in your application:

```yaml
version: 1
telemetry:
  identity:
    mode: pseudonymous
    hash_key_env: APP_TELEMETRY_USER_HASH_KEY
  resources:
    enabled: true
    sample_seconds: 5
  export:
    interval_ms: 30000
  requests:
    exclude: [/health, /healthz]
  browser:
    enabled: true
    origin_env: APP_TELEMETRY_BROWSER_ORIGIN
    pages: [home, review]
    events: [page_view, feature_used]
  metrics:
    app.custom.review.requests:
      kind: counter
      dimensions:
        outcome: [ok, error]
  routes:
    'POST /api/review':
      feature: review
      counter: app.custom.review.requests
      event: feature.completed
      outcome_from: http_status
```

The wheel parses and validates this file. On each matching request, it adds the feature label, increments the declared counter, and logs completion. HTTP 200–399 is `ok`; other statuses are `error`. Use normalized templates such as `GET /items/{item_id}`, not a specific item ID or Litestar's type annotation. Route features/events enter their allowlists automatically.

Other routes still receive ordinary HTTP instrumentation. Exclusions are exact paths. YAML loads once at startup; redeploy/restart after changes. See the [full configuration contract](docs/telemetry-yaml.md).

### 3. Register one plugin in the existing Litestar app

In your existing Python entry point, keep your route handlers and add:

```python
from pathlib import Path
from app_telemetry.litestar import TelemetryPlugin

telemetry_plugin = TelemetryPlugin.from_file(
    Path(__file__).with_name("telemetry.yaml")
)

# Add telemetry_plugin to the plugins list in your existing Litestar(...):
# app = Litestar(your_existing_handlers, plugins=[..., telemetry_plugin])
```

Merge it with existing plugins rather than creating a second app. The plugin owns startup/shutdown, request tracing, HTTP metrics, browser relay, and resource sampling. Do not also wrap inbound requests with another OTel instrumentor. No custom CPU-load endpoint or per-request counter call is needed for these standard measurements.

For a local backend smoke check, set `APP_TELEMETRY_EXPORT_MODE=console` and leave `APP_TELEMETRY_TRUST_PROXY_HEADERS` unset/false before starting your normal server. Request spans and metrics print to the console; authenticated browser relay/user attribution requires the configured trusted ingress.

### 4. Configure Databricks Apps export and identity

In your app's **Settings → App telemetry configuration**, configure these destinations, save, and redeploy:

```text
YOUR_CATALOG.observability.otel_logs
YOUR_CATALOG.observability.otel_spans
YOUR_CATALOG.observability.otel_metrics
```

Provision the schema/permissions and a secret resource as in demo steps 4–5, using your app's own service principal. Merge these environment entries into your existing `app.yaml`:

```yaml
env:
  - name: APP_TELEMETRY_EXPORT_MODE
    value: otlp
  - name: APP_TELEMETRY_ENVIRONMENT
    value: model
  - name: APP_TELEMETRY_TRUST_PROXY_HEADERS
    value: "true"
  - name: APP_TELEMETRY_USER_HASH_KEY
    valueFrom: telemetry-user-hash-key
  - name: APP_TELEMETRY_BROWSER_ORIGIN
    value: https://YOUR_APP.databricksapps.com
```

Bind `telemetry-user-hash-key` to your secret scope/key in the app's resources, as shown in the [demo bundle](demo/databricks.yml). `valueFrom` is a resource alias, not a secret value. Enable proxy-header trust only behind authenticated Databricks Apps ingress. Pseudonymous identity needs the secret and trusted identity headers; missing identity stays missing. Do not copy a secret into YAML or frontend code.

### 5. Optionally add React events

Backend instrumentation works without a frontend package. To record page views and explicit UI actions, build the React package here:

```sh
cd packages/react
npm ci
npm pack
```

Copy the resulting `.tgz` to your frontend project and install it with `npm install ./PATH_TO_TARBALL.tgz`. It is a local artifact, not a package published to npm.

In your browser entry point, create the client once and wrap your existing app:

```tsx
import { createTelemetry, TelemetryProvider } from '@app-telemetry/app-telemetry-react';

const client = createTelemetry({
  pages: ['home', 'review'],
  events: ['page_view', 'feature_used'],
});

// In your existing createRoot(...).render(...):
// <TelemetryProvider client={client}><App /></TelemetryProvider>
```

Inside a component rendered under that provider:

```tsx
import { usePageView, useTelemetry } from '@app-telemetry/app-telemetry-react';

function ReviewPage() {
  usePageView('review');
  const telemetry = useTelemetry();
  return <button onClick={() => telemetry.track('feature_used', { page: 'review' })}>
    Open review
  </button>;
}
```

Keep client page/event names aligned with YAML. Events go to the same-origin `/api/telemetry` route, where the backend validates them. No browser collector credentials are needed. See the [React guide](packages/react/README.md) for correlating an action with an API trace and managing client lifetime.

### 6. Add explicit hooks only where semantics are needed

SQL/model calls are not intercepted automatically. If you need dependency timing or a business outcome that HTTP status cannot express, create one shared runtime in `telemetry_setup.py`:

```python
from pathlib import Path
from app_telemetry import Telemetry, TelemetryConfig
from app_telemetry.litestar import TelemetryPlugin

telemetry = Telemetry(TelemetryConfig.from_file(
    Path(__file__).with_name("telemetry.yaml")
))
telemetry_plugin = TelemetryPlugin(telemetry)
```

Register **this** plugin in step 3, replacing `TelemetryPlugin.from_file(...)`, then import the shared runtime at the relevant call site:

```python
from telemetry_setup import telemetry

with telemetry.dependency("sql-warehouse", "query"):
    result = run_your_existing_query()

# Example: a review can fail its business check while returning HTTP 200.
# This distinct event must be added to telemetry.events in YAML first.
telemetry.event("review.assessed", feature="review", ok=review_passed)
```

Keep the YAML route-completion event; do not emit it a second time in your handler. Only add the business event if you need that separate outcome. Cross-process trace propagation also remains explicit; the demo's [session.py](demo/apps/agent/session.py) and [mcp_server.py](demo/apps/agent/mcp_server.py) illustrate the Claude/MCP case.

### 7. Confirm the integration

Call a configured route and inspect the UC queries from demo step 8, using your app name. Expect request spans, HTTP/resource metrics, and your YAML counter/event. Browser events additionally require the correct origin, allowlists, and authenticated ingress. Dependency spans appear only for instrumented calls.

| Component | Responsibility |
| --- | --- |
| Your app | Register the plugin, supply YAML, send chosen UI events, wrap chosen dependency/business operations. |
| Python wheel | Parse YAML, collect standard measurements, apply route rules, manage OTel providers and export. |
| Native Apps collector | Receive backend OTLP and export to configured UC telemetry tables. |
| Unity Catalog | Durable storage, permissions, SQL analytics and dashboard data. |

## Troubleshooting

| Symptom | Check |
| --- | --- |
| Package installation fails | App build logs, wheel upload/path, pinned dependency availability, and approved package-index access. |
| Cannot deploy because compute is stopped/starting | Start compute and wait for it to be active before `apps deploy`. |
| Model call fails | Endpoint availability, app `CAN QUERY` binding, and Anthropic-compatible agent serving path. |
| Tool SQL fails | User authorization with SQL scope, user warehouse/table access, and matching `TREATY_TABLE`. |
| No telemetry tables/data | Native destination configuration, operator/app grants, successful redeploy, and ingestion delay. |
| Browser relay returns 401/403 | App authorization, exact origin, page/event allowlists, trusted ingress, and secret binding. Keep local header trust disabled. |
| Custom route counter is absent | Exact method/normalized template in YAML, successful startup, and traffic after redeploy. |
| Dashboard links are empty | This repo does not deploy a dashboard. Use SQL directly or configure your own dashboard URL. |

## Development and limits

```sh
uv run pytest
uv run ruff check src tests scripts examples
uv build
cd packages/react
npm ci
npm test
```

The package and demo have been checked with real Claude tool use, SQL retrieval and correlated UC telemetry in a test workspace. Private run evidence and workspace identifiers are excluded; revalidate in your environment.

Export is best effort. Complete job-log collection, verified crash causes, retention enforcement, multi-instance concurrency and production overhead/freshness targets require additional design and acceptance testing. Readable identity is not required on every request. See [requirements coverage](docs/requirements.md), [security boundaries](docs/security.md), and [native platform planning](docs/platform-research.md).
