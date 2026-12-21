# Security, privacy and telemetry boundaries

## Authentication and authorization

- `trust_proxy_headers=False` by default. Only enable it behind the Databricks Apps authenticated
  ingress (or a separately verified reverse proxy that strips and sets identity headers).
  It is not a signature check. Direct access to the process would allow spoofing those headers.
- Browser identity comes exclusively from trusted backend headers, never from event JSON.
  Service-principal/OBO requests must be validated in the pilot: an app service principal is
  not automatically a readable human identity. Missing identity remains missing.
- `APP_TELEMETRY_USER_HASH_KEY` must contain at least 32 secret bytes. Provision via an Apps secret
  resource, reuse within one Model Space if cross-app distinct counts are intended, and rotate
  according to policy. Rotation changes pseudonyms; different keys cannot be joined. HMAC is
  pseudonymization, not anonymization. Do not put the secret into resource attributes or SQL.
- The relay requires an exact allowlisted Origin, JSON content type, authenticated proxy email,
  and no cross-site Fetch Metadata indicator. Do not enable permissive CORS. These checks are
  not a general-purpose authentication system and do not make browser telemetry authoritative.
- Forward W3C trace context to approved downstream services only. This package never reads or
  forwards access tokens. Authentication and OBO scope forwarding remain the app's responsibility.

## Data minimization

- Package spans contain route templates, declared features, bounded status/method/dependency
  labels and authenticated identity. No query strings, raw paths, headers, bodies, SQL, prompts,
  stack traces, exception messages, DOM or document data are captured.
- `event()` only accepts declared static event/feature names and a boolean outcome. Existing
  Python `logging` is not intercepted. Platform/native stdout can still contain sensitive
  application data and must be reviewed independently. Startup/background/infrastructure logs
  may have no user or trace, and a stopped process cannot report its own crash.
- Custom metric definitions bound dimension combinations; no built-in metric uses a user,
  request or trace ID dimension. Per-process metrics include PID only for bounded process-tree
  observations; they are not permanent process identities. Owned metric providers cap each
  process instrument at 1024 attribute sets, with excess folded into OTel's overflow series.
  Monitor overflow/cardinality in long-lived workers; injected providers own their own limits.
- Process inspection reads CPU/memory/thread/name metadata for the worker tree, not command
  lines or process environment (which can contain tokens/prompts). At most 256 processes are
  inspected per sample. Unknown limits are omitted rather than reporting node resources.
- The relay rejects unknown fields before emitting anything. A batch has at most 20 events
  and the HTTP body limit is 32 KiB. Durations are finite, nonnegative, and at most five minutes.
  Static allowlists are not a license to put PII into configuration identifiers.
- Only `app.name`, `app.id` and `workspace.id` are retained from environment resource attributes.
  Package/SDK/service/instance/environment labels are added explicitly. Generic resource
  detectors and per-user resource attributes are not loaded by this runtime.
- Trace headers and client durations are untrusted correlation/analytics hints. The SDK's
  error spans contain status only, not exception payloads. Do not install unrelated automatic
  request/SQL/HTTP instrumentation without reviewing its exported data.

## Governance

Use one observability schema per Model Space. Do not grant generic analytics consumers SELECT
on raw telemetry tables, schema-wide inherited SELECT, or support-detail views. The template
has no hardcoded employee bypass. Mask email, name **and HMAC key** from non-support detail
queries. Aggregate usage views compute internally from raw keys without exposing them.

Grant analytics only the aggregate views (`v_app_active_users`, `v_app_feature_usage`,
`v_app_request_performance`, compute/dependency/load views as approved). Grant support the
reviewed detail views and platform teams the minimal raw access they need. Validate view
ownership/privileges, dashboard execution identity and inherited grants in the real workspace.
Small aggregate groups can still reveal behavior; consider minimum group thresholds or access
restrictions. No policy is applied remotely by this repository.

## Operational limits

The browser is best effort with a bounded queue, no persistence/retry and no audit guarantees.
Authenticated users can still generate excessive valid telemetry: apply per-app/per-user rate
limits at a trusted ingress and set ingestion budgets before production. Bounded batches are
not a substitute for rate limiting. Native OTLP exporters batch/retry subject to their SDK
limits; inspect exporter diagnostics and raw-table freshness. Do not claim exactly-once export.

Graceful shutdown is bounded by SDK/exporter timeouts and the platform grace period. SIGKILL,
OOM, process/container loss and abrupt browser close can drop final telemetry. This package
does not intercept signals or shut down providers injected by an application. A single worker
owns its own providers; initialize after forking if using a pre-fork server. No auto-restart or
external health probe is provisioned.

Retention is unresolved in the source requirements. Native UC persistence is not a retention,
archival or deletion policy. Define raw versus aggregate retention and erasure procedures,
including trace/log identity and Delta history, before production. Never run destructive cleanup
based only on these templates.
