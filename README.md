# App telemetry

Configurable OpenTelemetry for React + Python/Litestar Databricks Apps. The Python wheel owns YAML parsing, request instrumentation, resource sampling and OTLP export. The native Databricks Apps collector persists records to governed Unity Catalog tables.

This is a reference implementation, not a Databricks-supported product. See [attribution](NOTICE.md).

## Quick start

```sh
uv sync --all-extras --locked
uv run uvicorn examples.litestar_app.app:app --port 8000 --no-access-log
```

The minimal example defaults to console telemetry and does not trust identity headers locally. Visit `/api/example` or POST `/api/review`.

Install the wheel with the `litestar` extra in your own app, add `telemetry.yaml`, and register the plugin:

```python
from litestar import Litestar
from app_telemetry.litestar import TelemetryPlugin

app = Litestar(
    route_handlers=[...],
    plugins=[TelemetryPlugin.from_file("telemetry.yaml")],
)
```

YAML declares route features, completion events, custom counters, resource collection and privacy policy. SQL/model dependency timings and business outcomes still require explicit hooks. Browser events require the React client or an explicit bounded relay.

## Contents

- `src/app_telemetry`: reusable Python package; environment variables use `APP_TELEMETRY_*`.
- `packages/react`: typed React telemetry client with tests.
- `examples`: minimal integrations.
- [Reference app](demo/README.md): one React + Litestar app with a real Claude Agent SDK tool loop and synthetic SQL data.
- [YAML configuration](docs/telemetry-yaml.md), [deployment](docs/deployment.md), [security](docs/security.md).
- [Requirements coverage](docs/requirements.md) and [native platform planning](docs/platform-research.md).
- `sql/views.sql`: parameterized analytics views for native Apps telemetry tables.

## Build and verify

```sh
uv run pytest
uv run ruff check src tests scripts examples
uv build
cd packages/react
npm ci
npm test
npm pack
```

The wheel is `dist/app_telemetry-0.3.0-py3-none-any.whl`. Package installation does not provision Unity Catalog objects or grant access. Deployment templates require your own workspace configuration and permissions.

Local validation passed 45 Python tests, 5 React tests and package builds. The source package and one-app reference flow were also checked in a Databricks test workspace with real Claude tool use, SQL retrieval and correlated UC telemetry; credentials, workspace identifiers and private run evidence are deliberately excluded here. Revalidate in your environment.

## Limits

Export is best effort. Complete job-log collection, verified crash causes, retention enforcement, multi-instance concurrency and production overhead/freshness targets require additional design and acceptance testing. Readable identity is not required for every request; pseudonymous identity and restricted support access are the recommended default.
