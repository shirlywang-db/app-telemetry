# Requirements and acceptance plan

Baseline: application usage, logging and performance requirements. “Implemented” below means
local package functionality, **not** production acceptance or an end-to-end Databricks test.

| Requirement | Implementation / current coverage | Remaining validation or gap |
| --- | --- | --- |
| Email and display name per interaction | Trusted proxy identity on request/UI spans and structured events | Verify real Apps headers, OBO/service-principal semantics, missing-name behavior; infrastructure logs cannot always identify a user |
| Daily/weekly/monthly active users | Aggregate `v_app_active_users`; HMAC keys, no user metric labels | Pilot timezone defaults UTC; validate identities and counts |
| New users | Daily/weekly/monthly first-observed windows | Confirm duplicated requirement wording; first-ever needs retained history or durable first-seen dimension, not this rolling raw history alone |
| Feature/API usage per user | Request/UI details; aggregate feature view and support-only feature-user view | Declare feature/page identifiers; UI and API events are not independent business transactions |
| Freshness under one hour | 30-second exporter default plus collector/table ingestion | Measure wall-clock event-to-query latency; not guaranteed by batch interval |
| Usage retention X months | Native UC storage persists independently of app shutdown | X not agreed; owner must set approved deletion/archive/aggregation policies |
| Model Space isolation | Dedicated catalog/schema destinations, explicit grants, masked support views | Operator must provision/review permissions; no cross-Model-Space collector destinations |
| Identity restricted to owners/support | Raw tables support/platform only; email/name/HMAC key fields gated | Test both support and ordinary consumer roles, including inherited grants and dashboard viewer identity |
| No payloads, prompts, document/client content or query strings | Package-controlled attributes and events; no raw URLs, error text, SQL, bodies, DOM or arbitrary log capture | Review app/native stdout and any independently installed instrumentation; package cannot redact already captured external logs |
| Reusable Litestar + React, low onboarding | One Litestar plugin plus environment; typed React provider/hooks; no separate Express service | Not zero-code feature/dependency semantics: explicit feature tags/custom metric definitions/call-site wrappers required |
| Documented UC objects | Column/view comments in SQL templates | Remote SQL schemas/DDL and grants need pilot execution |
| Persistent app/system/HTTP logs | Native Apps telemetry export; package adds controlled trace/user-linked events | Enable native export and test redeploy/stop durability; arbitrary application stdout is not converted into structured identity-aware logs |
| Self-service app/time/severity/keyword search | Support-only `v_app_logs` queryable using SQL WHERE/LIKE filters | AI/BI dashboard and optional search index deployment not included |
| App/env/time/severity/user/correlation on logs | Resource labels, OTel timestamps/severity, request context for package events | Startup/background/platform logs legitimately lack request/user; jobs may have pseudonym only |
| Classic + serverless job logs in same tables and retention | `jobs.py` demonstrates explicit W3C job correlation and safe lifecycle events | **Partial**: job exporters/auth/network setup and driver/executor/platform log collection are not automatic; validate both compute types separately |
| Per-instance CPU/memory versus instance limits | Derived v2/v1 cgroup collector, per-instance resource labels | Unavailable quotas remain absent; operator may supply explicitly nominal limits; inspect mount layout/cpuset limits in pilot |
| Processes, threads, CPU, RSS | Per-PID metrics for worker and descendants, max 256 processes per sample and 1024 attribute sets per instrument | Other workers/siblings are not inspected; shared pages can inflate summed RSS; PID reuse within a minute can merge samples; overflow loses individual detail |
| Endpoint throughput, p50/p95/p99, 4xx vs 5xx | Controlled server spans, request counter and seconds histogram; SQL performance view | Validate unmatched routes, streaming and aborted connections; export is best effort, not lossless accounting |
| Concurrent users / in-flight load | Up/down request metric and distinct in-flight user gauge per worker | Sampled gauges miss subinterval peaks; never sum per-worker user counts as global distinct users or sum peaks as an exact global peak |
| Uptime / restarts / crashes and reason | Worker uptime, start/stop events, heartbeats, health-gap view | **Partial**: external Apps-status probe needed; gap is not proof of crash; no fabricated OOM/health-check reason |
| SQL warehouse, Lakebase, LLM/model, jobs latency/errors | Explicit `dependency(...)` span/metric wrapper with fixed categories | Wrap representative call sites; no blanket driver/HTTP auto-instrumentation or automatic job-run wait-time inference |
| At most one-minute granularity; query within five minutes | Five-second resource sampling, 30-second export defaults; rolling sampled memory peaks | Measure a one-minute load spike in UC with ingestion timestamps; no freshness SLA claimed |
| Detailed metrics retention X days | Governed Delta storage | X not agreed; approved retention automation required |
| Under 2% CPU overhead | Sampler CPU estimate exported; bounded process inspection and labels | Benchmark the **entire** SDK/exporter/client pipeline under real load. Sampler CPU alone is not total overhead |
| LLM token/user cost tracking (section 2.4) | Out of scope pending the separately referenced specification | Obtain 2.4 and align AI Gateway/serving usage sources and authorization; do not infer token counts from request counts |

## Pilot exit criteria

1. Pick one actual React/Litestar app and one Model Space. Agree usage/log/metric retention,
   support and analytics groups, environments, owner and privacy review. Use synthetic test data.
2. Enable the native collector. Exercise a static route, parameterized route, 4xx, 5xx,
   overlapping requests from two authenticated users, browser event, custom metric, dependency
   call, graceful redeploy and unclean stop. Match trace IDs across request/UI/package events.
3. Confirm query strings, test prompts, customer IDs, SQL, exception messages, access tokens,
   cookies and forwarded authorization headers are absent from **all three** raw tables.
   Native stdout must be included in this check, not just SDK exporter mocks.
4. Inspect actual native schemas using `DESCRIBE TABLE`; render/run the SQL under an approved
   owner and verify support versus analytics roles. Compare raw counts to expected test actions.
5. Generate CPU/memory spikes lasting one minute. Record emission/ingestion/query timestamps and
   verify the proposed five-minute limit, including exporter retries and ingestion outages.
6. Benchmark baseline versus telemetry-enabled app: median/p95 latency, total process CPU,
   resident memory, network, table growth and cost at representative concurrency. Target <2%
   CPU overhead; the prototype's sampler measurement is insufficient evidence.
7. Check cgroup quotas/limits and horizontally scaled workers. Verify container metrics are not
   double-counted and user/concurrency aggregates have the documented scope.
8. Separately exercise a classic and a serverless triggered job with reviewed authentication
   and propagation. Require run/name/user/trace correlation and full log-source coverage before
   declaring the job-log requirements complete. Run an external availability/Apps-status probe.
9. Assign retention enforcement, ingestion health alerting, budget/rate limits and upgrade owners.

Outstanding decisions do not block local development; they do block a production sign-off.
