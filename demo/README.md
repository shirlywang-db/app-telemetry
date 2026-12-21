# One-app reference demo

React is served by the Python/Litestar app. The real Claude Agent SDK harness launches FastMCP SQL tools, then an inline model call reviews the answer. All records are synthetic.

## Build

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

The frontend includes a dependency lockfile. It is built for static serving and does not start a separate Node server. For a reusable React telemetry client rather than the demo's small inline relay, see `packages/react`.

## Configure and deploy

1. Replace `YOUR_*` placeholders in `demo/databricks.yml`, `demo/apps/agent/app.yaml` and `demo/sql/setup_treaties.sql`. The app's `TREATY_TABLE`, SQL table and telemetry destinations must use the intended catalog/schema. Set the exact browser origin after the app URL is known. Set an optional dashboard URL in `app.yaml`.
2. Create a dedicated observability schema and secret scope. Store a random secret of at least 32 bytes under `user-hash-key`; never commit the value. Bind it using the Apps secret resource.
3. Execute the synthetic treaty SQL after creating its schema. The SQL overwrites the example treaty table; use a dedicated demo schema.
4. Confirm the configured agent/reviewer endpoints are available in your workspace. Grant the app access to those endpoints, the warehouse, and the telemetry schema. Users require access to the synthetic table and warehouse because tool queries run on their behalf.
5. Validate and deploy the bundle, start app compute if needed, then activate its uploaded source:

```sh
cd demo
databricks bundle validate --profile YOUR_PROFILE
databricks bundle deploy --profile YOUR_PROFILE
databricks apps start app-treatybot-agent --profile YOUR_PROFILE
databricks apps deploy app-treatybot-agent \
  --source-code-path /Workspace/Users/YOUR_USER/.bundle/app-treatybot-observability/dev/files/apps/agent \
  --profile YOUR_PROFILE
```

Use the actual source path printed by your bundle; do not copy another workspace's path. Native Apps telemetry creates the configured tables when permissions allow. See `docs/deployment.md` for grant and export guidance.

## Walkthrough

Start on **Demo overview** with the functional and nonfunctional requirements. Open **Treaty Assistant** and ask: “What are the retention and limit for treaty T-102?” Expect USD 1,000,000 retention, USD 20,000,000 limit, a `lookup_treaty` tool call and a reviewer verdict. Use the returned trace ID to query the configured `otel_spans` table. The request, `llm.generate`, `sql-warehouse.query` and `model-serving.generate` spans should share that trace.

Inspect `telemetry.yaml`, `telemetry_setup.py`, `main.py`, `session.py` and `mcp_server.py` to distinguish configuration-driven request/resource measurements from explicit business/dependency hooks. Unity Catalog stores and governs the exported records; it does not instrument application code.

The optional error/CPU controls require `TREATYBOT_DEMO_ENDPOINTS=1`; set it to `0` outside demonstrations. They intentionally return a controlled error or run a bounded ten-second CPU pulse.
