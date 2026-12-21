# Configure telemetry with YAML (version 0.3.0)

Apps declare common telemetry in a versioned file and register a Litestar plugin:

```python
from app_telemetry.litestar import TelemetryPlugin

app = Litestar(route_handlers=[...], plugins=[
    TelemetryPlugin.from_file('telemetry.yaml'),
])
```

Resolve the path relative to `__file__` if the working directory can vary. The file is loaded
once at construction; changes take effect after restart/redeploy. The existing Python API remains
supported. No constructor patching or `opentelemetry-instrument` command is necessary.

```yaml
version: 1
telemetry:
  environment: model
  export:
    mode: otlp
    interval_ms: 30000
  identity:
    mode: pseudonymous
    trust_proxy_headers: true
    hash_key_env: APP_TELEMETRY_USER_HASH_KEY
  resources:
    enabled: true
    sample_seconds: 5
  requests:
    exclude: [/health, /healthz]
  browser:
    enabled: true
    origin_env: APP_TELEMETRY_BROWSER_ORIGIN
    pages: [home]
    events: [page_view, ask_question]
  metrics:
    app.custom.questions:
      kind: counter
      dimensions:
        outcome: [ok, error]
  routes:
    'POST /api/ask':
      feature: ask_treatybot
      counter: app.custom.questions
      event: question.completed
      outcome_from: http_status
```

The rule assigns the feature and emits one custom counter increment and one structured log
record for each matching request. No counter/event calls or feature annotation are required in
the handler. All ordinary HTTP telemetry still comes from the plugin. On completion, 200–399
means `ok`; other statuses mean `error`. A request that raises before response start uses 500.
A review FLAG inside an HTTP 200 response remains an HTTP success. Use an explicit business
event for that distinct outcome instead of inferring it from a body or changing the meaning of
an HTTP counter. Browser events and API events describe different observation points.

Rules match Litestar's normalized **route template**, for example `POST /items/{item_id}`,
not a concrete `/items/123` value or the annotation `/{item_id:str}`. Matching is exact and
method-specific; query strings are never matched or read. YAML rules take precedence over
`opt={"feature": ...}`. A route counter must be declared as a counter with precisely
`outcome: [ok, error]`. Route features/event names are automatically added to their allowlists.
Do not also increment a counter or emit the same completion event in handler code.
Exclusions are exact paths; wildcard exclusions are rejected. Excluded routes and the relay
are outside inbound request measurement. Streaming requests are counted when ASGI completes.

## Configuration contract

| Section | Supported fields |
| --- | --- |
| telemetry | service_name, environment, export, identity, requests, resources, browser, features, events, metrics, routes, dependency_operations |
| export | mode (`otlp`, `console`, `none`), interval_ms (integer 1000–60000) |
| identity | mode (`pseudonymous`, `readable`, `none`), trust_proxy_headers (boolean), hash_key_env (environment variable name) |
| resources | enabled, sample_seconds, nominal_cpu_cores, nominal_memory_bytes |
| requests | exclude (list of exact paths) |
| browser | enabled, path, events, pages, origins (list), origin_env (one exact origin from environment) |
| metrics | named definitions: kind (`counter`, `histogram`, `gauge`), unit, dimensions (bounded values) |
| routes | `METHOD /template` mapped to feature, optional counter/event, outcome_from (`http_status` only) |

YAML-based configuration defaults to pseudonymous identity. The older Python constructor
retains its readable-identity default for compatibility. Header trust remains disabled unless
configured or enabled through the environment; enabling it requires the HMAC secret. Secrets
are read through `hash_key_env` or the existing APP_TELEMETRY_USER_HASH_KEY environment setting, never
stored as literal YAML. UC permissions and native platform logs retain their own governance.

Precedence: environment defaults → explicit YAML → explicit Python overrides. For example:

```python
plugin = TelemetryPlugin.from_file('telemetry.yaml',
    config_overrides={'export_mode': 'console', 'trust_proxy_headers': False})
```

The parser rejects unknown fields, duplicate keys, aliases, executable YAML tags, malformed
rules and oversized files. It does not evaluate expressions, dynamically import functions,
inspect response payloads or expand arbitrary `${...}` strings. Origins are exact and the
browser relay rejects calls without approved origin and authenticated context. The endpoint,
protocol and exporter authentication continue to use standard runtime OTEL environment settings.

## Explicit integrations that remain

- **React:** a shared provider/client or the demo's event helper must still observe page/actions
  and send the declared events. YAML defines accepted events; it does not attach DOM listeners.
- **Dependencies:** the current release retains `telemetry.dependency(...)` wrappers. Generic
  HTTP host/path interception and a `dependencies.http` section are not implemented and are
  rejected rather than silently ignored.
- **Business outcomes:** emit a declared event or custom metric at the actual business transition.
  Manual counters/histograms/gauges can be declared under `metrics` and recorded through the API.
- **Claude/MCP:** the demo still passes parent context to the tool subprocess explicitly. Child
  runtimes use the same YAML with browser/resource collection and header trust overridden off.
- **UC:** configure Apps export destinations, grants, retention and analytics views centrally.
  This YAML does not create remote UC objects or credentials.

When explicit helpers are needed, share the plugin's runtime:

```python
plugin = TelemetryPlugin.from_file('telemetry.yaml')
telemetry = plugin.telemetry
# Existing explicit dependency/business hooks can use telemetry.
app = Litestar(route_handlers=[...], plugins=[plugin])
```

The demo's `telemetry_setup.py` uses `TelemetryConfig.from_file` to share the runtime with
MCP process code. Its previous identity monkey-patch and manual question counter are removed.
The demo counter now measures the complete /api/ask HTTP outcome, including inline review-call
failures and client errors. That differs from the prior harness-result-only counter semantics;
compare historical points accordingly and do not sum cumulative samples.
