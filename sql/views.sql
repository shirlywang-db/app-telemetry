CREATE OR REPLACE FUNCTION __CATALOG__.__SCHEMA__.app_can_see_users()
RETURNS BOOLEAN
COMMENT 'Readable identity and pseudonymous interaction-level access: approved Model Space support group only.'
RETURN is_account_group_member('__SUPPORT_GROUP__');

CREATE OR REPLACE VIEW __CATALOG__.__SCHEMA__.v_app_requests (
  ts COMMENT 'Request start timestamp UTC', date COMMENT 'Request date UTC',
  app COMMENT 'OTel service name', environment COMMENT 'Configured Model Space environment',
  instance_id COMMENT 'Container or pod ID', worker_id COMMENT 'Unique worker lifetime ID',
  user_key COMMENT 'HMAC user key, support only; not a metric dimension',
  user_email COMMENT 'Authenticated proxy email, support only', user_name COMMENT 'Proxy display name, support only',
  feature COMMENT 'Allowlisted feature identifier', route COMMENT 'Route template, never a raw URL',
  method COMMENT 'HTTP method', status_code COMMENT 'HTTP status code',
  is_4xx COMMENT 'Client error indicator', is_5xx COMMENT 'Server error indicator',
  latency_ms COMMENT 'Server request duration in milliseconds', trace_id COMMENT 'Distributed trace correlation ID'
)
COMMENT 'Support-detail view derived from Yash Balar reference pattern; package server spans only. No payloads.'
AS SELECT time, to_date(time), service_name,
  resource.attributes:['deployment.environment']::STRING,
  resource.attributes:['app.instance.id']::STRING,
  resource.attributes:['service.instance.id']::STRING,
  CASE WHEN __CATALOG__.__SCHEMA__.app_can_see_users() THEN attributes:['enduser.key']::STRING END,
  CASE WHEN __CATALOG__.__SCHEMA__.app_can_see_users() THEN attributes:['enduser.id']::STRING END,
  CASE WHEN __CATALOG__.__SCHEMA__.app_can_see_users() THEN attributes:['enduser.name']::STRING END,
  attributes:['app.feature']::STRING, attributes:['http.route']::STRING,
  attributes:['http.request.method']::STRING, attributes:['http.response.status_code']::INT,
  attributes:['http.response.status_code']::INT BETWEEN 400 AND 499,
  attributes:['http.response.status_code']::INT >= 500,
  (end_time_unix_nano - start_time_unix_nano) / 1e6, trace_id
FROM __CATALOG__.__SCHEMA__.__PREFIX__otel_spans
WHERE kind = 'SPAN_KIND_SERVER' AND instrumentation_scope.name = 'app_telemetry';

CREATE OR REPLACE VIEW __CATALOG__.__SCHEMA__.v_app_ui_events (
  ts COMMENT 'Client event completion as observed by server UTC', app COMMENT 'OTel service name',
  environment COMMENT 'Model Space environment', user_key COMMENT 'HMAC user key, support only',
  user_email COMMENT 'Authenticated proxy email, support only',
  event COMMENT 'Allowlisted event name', page COMMENT 'Allowlisted page identifier, not a path',
  duration_ms COMMENT 'Client-reported duration; untrusted and bounded', ok COMMENT 'Client-reported outcome',
  trace_id COMMENT 'Browser supplied correlation; untrusted, not an audit identifier'
)
COMMENT 'Strictly validated React events relayed through Litestar. Browser identity fields are rejected.'
AS SELECT timestamp_micros(end_time_unix_nano DIV 1000), service_name,
  resource.attributes:['deployment.environment']::STRING,
  CASE WHEN __CATALOG__.__SCHEMA__.app_can_see_users() THEN attributes:['enduser.key']::STRING END,
  CASE WHEN __CATALOG__.__SCHEMA__.app_can_see_users() THEN attributes:['enduser.id']::STRING END,
  attributes:['ui.event']::STRING, attributes:['ui.page']::STRING,
  attributes:['app.duration_ms']::DOUBLE, attributes:['ui.ok']::BOOLEAN, trace_id
FROM __CATALOG__.__SCHEMA__.__PREFIX__otel_spans
WHERE instrumentation_scope.name = 'app_telemetry' AND attributes:['ui.event'] IS NOT NULL;

CREATE OR REPLACE VIEW __CATALOG__.__SCHEMA__.v_app_active_users (
  app COMMENT 'OTel service name', environment COMMENT 'Model Space environment', date COMMENT 'UTC calendar day',
  dau COMMENT 'Distinct users on this day', wau COMMENT 'Distinct users in trailing seven days including this day',
  mau COMMENT 'Distinct users in trailing thirty days including this day',
  new_daily COMMENT 'First-observed users on this day', new_weekly COMMENT 'First-observed users in trailing seven days',
  new_monthly COMMENT 'First-observed users in trailing thirty days'
)
COMMENT 'Aggregate-only activity. First-observed is relative to retained history, not lifetime unless history is retained. No identities are exposed.'
AS WITH activity AS (
  SELECT DISTINCT service_name AS app, resource.attributes:['deployment.environment']::STRING AS environment,
    to_date(time) AS day, attributes:['enduser.key']::STRING AS user_key
  FROM __CATALOG__.__SCHEMA__.__PREFIX__otel_spans
  WHERE instrumentation_scope.name = 'app_telemetry' AND attributes:['enduser.key'] IS NOT NULL
    AND (kind = 'SPAN_KIND_SERVER' OR attributes:['ui.event'] IS NOT NULL)
), days AS (
  SELECT app, environment, explode(sequence(min(day), current_date(), INTERVAL 1 DAY)) AS day
  FROM activity GROUP BY app, environment
), first_seen AS (
  SELECT app, environment, user_key, min(day) AS first_day FROM activity GROUP BY app, environment, user_key
)
SELECT days.app, days.environment, days.day,
  count(DISTINCT CASE WHEN activity.day = days.day THEN activity.user_key END),
  count(DISTINCT CASE WHEN activity.day >= date_sub(days.day, 6) THEN activity.user_key END),
  count(DISTINCT activity.user_key),
  count(DISTINCT CASE WHEN first_seen.first_day = days.day THEN first_seen.user_key END),
  count(DISTINCT CASE WHEN first_seen.first_day >= date_sub(days.day, 6) THEN first_seen.user_key END),
  count(DISTINCT CASE WHEN first_seen.first_day >= date_sub(days.day, 29) THEN first_seen.user_key END)
FROM days
LEFT JOIN activity ON activity.app = days.app AND activity.environment = days.environment
  AND activity.day BETWEEN date_sub(days.day, 29) AND days.day
LEFT JOIN first_seen ON first_seen.app = activity.app AND first_seen.environment = activity.environment AND first_seen.user_key = activity.user_key
GROUP BY days.app, days.environment, days.day;

CREATE OR REPLACE VIEW __CATALOG__.__SCHEMA__.v_app_feature_usage (
  date COMMENT 'UTC date', app COMMENT 'OTel service name', environment COMMENT 'Model Space environment',
  source COMMENT 'api or ui; do not sum as if independent business actions',
  feature COMMENT 'Backend feature or frontend event identifier', uses COMMENT 'Interaction count',
  errors COMMENT 'HTTP 5xx or unsuccessful UI event count'
)
COMMENT 'Aggregate-only feature usage. API and UI interactions may describe the same action.'
AS SELECT to_date(time), service_name, resource.attributes:['deployment.environment']::STRING,
  CASE WHEN kind = 'SPAN_KIND_SERVER' THEN 'api' ELSE 'ui' END,
  coalesce(attributes:['ui.event']::STRING, attributes:['app.feature']::STRING),
  count(*), count_if(attributes:['http.response.status_code']::INT >= 500 OR attributes:['ui.ok']::BOOLEAN = false)
FROM __CATALOG__.__SCHEMA__.__PREFIX__otel_spans
WHERE instrumentation_scope.name = 'app_telemetry' AND (kind = 'SPAN_KIND_SERVER' OR attributes:['ui.event'] IS NOT NULL)
GROUP BY ALL;

CREATE OR REPLACE VIEW __CATALOG__.__SCHEMA__.v_app_feature_users (
  date COMMENT 'UTC date', app COMMENT 'OTel service name', environment COMMENT 'Model Space environment',
  feature COMMENT 'Backend feature identifier', user_key COMMENT 'Support-only HMAC pseudonym',
  user_email COMMENT 'Support-only readable identity', uses COMMENT 'Requests by this user and feature'
)
COMMENT 'Support-only per-user feature usage; no user-key data is returned to other roles.'
AS SELECT date, app, environment, feature, user_key, user_email, count(*)
FROM __CATALOG__.__SCHEMA__.v_app_requests
WHERE __CATALOG__.__SCHEMA__.app_can_see_users() AND user_key IS NOT NULL
GROUP BY ALL;

CREATE OR REPLACE VIEW __CATALOG__.__SCHEMA__.v_app_request_performance (
  minute COMMENT 'UTC minute', app COMMENT 'App service', environment COMMENT 'Environment', route COMMENT 'Endpoint template',
  requests COMMENT 'Requests started in minute', requests_per_second COMMENT 'Count divided by sixty, not instantaneous RPS',
  p50_ms COMMENT 'Approximate median duration', p95_ms COMMENT 'Approximate p95 duration', p99_ms COMMENT 'Approximate p99 duration',
  errors_4xx COMMENT '4xx count', errors_5xx COMMENT '5xx count'
)
COMMENT 'Minute-level endpoint performance from unsampled package server spans.'
AS SELECT date_trunc('MINUTE', ts), app, environment, route, count(*), count(*) / 60.0,
  percentile_approx(latency_ms, 0.50), percentile_approx(latency_ms, 0.95), percentile_approx(latency_ms, 0.99),
  count_if(is_4xx), count_if(is_5xx)
FROM __CATALOG__.__SCHEMA__.v_app_requests GROUP BY ALL;

CREATE OR REPLACE VIEW __CATALOG__.__SCHEMA__.v_app_concurrency (
  minute COMMENT 'UTC minute', app COMMENT 'App service', environment COMMENT 'Environment',
  instance_id COMMENT 'Container instance', worker_id COMMENT 'Worker lifetime',
  peak_in_flight COMMENT 'Peak sampled concurrent requests within this worker; short requests may be missed',
  peak_active_users COMMENT 'Peak sampled distinct users with an in-flight request within this worker'
)
COMMENT 'Worker-level sampled load. Sum of worker peaks is an upper bound, not an exact app-wide peak or distinct user count.'
AS WITH samples AS (
  SELECT time, service_name AS app, resource.attributes:['deployment.environment']::STRING AS environment,
    resource.attributes:['app.instance.id']::STRING AS instance_id,
    resource.attributes:['service.instance.id']::STRING AS worker_id,
    sum(CASE WHEN name = 'app.http.active_requests' THEN sum.value ELSE 0 END) AS in_flight,
    max(CASE WHEN name = 'app.http.active_users' THEN gauge.value END) AS active_users
  FROM __CATALOG__.__SCHEMA__.__PREFIX__otel_metrics
  WHERE name IN ('app.http.active_requests', 'app.http.active_users')
  GROUP BY ALL
)
SELECT date_trunc('MINUTE', time), app, environment, instance_id, worker_id, max(in_flight), max(active_users)
FROM samples GROUP BY ALL;

CREATE OR REPLACE VIEW __CATALOG__.__SCHEMA__.v_app_compute (
  minute COMMENT 'UTC minute', app COMMENT 'App service', environment COMMENT 'Environment', instance_id COMMENT 'Container instance',
  cpu_cores COMMENT 'Mean sampled container CPU cores; duplicate worker observations averaged, never summed',
  cpu_limit COMMENT 'CPU limit or explicit nominal value', cpu_limit_source COMMENT 'cgroup or nominal',
  memory_peak_bytes COMMENT 'Peak sampled container memory', memory_limit_bytes COMMENT 'Memory limit or explicit nominal value',
  memory_limit_source COMMENT 'cgroup or nominal', cpu_utilization COMMENT 'CPU usage divided by limit',
  memory_utilization COMMENT 'Sampled memory peak divided by limit', sampler_cpu_cores COMMENT 'Largest observed single-worker sampler CPU estimate'
)
COMMENT 'Container metrics derived from Yash cgroup collector. Missing limits stay NULL. No host metrics are substituted.'
AS SELECT date_trunc('MINUTE', time), service_name, resource.attributes:['deployment.environment']::STRING,
  resource.attributes:['app.instance.id']::STRING,
  avg(CASE WHEN name = 'app.container.cpu.usage' THEN gauge.value END),
  max(CASE WHEN name = 'app.container.cpu.limit' THEN gauge.value END),
  max(CASE WHEN name = 'app.container.cpu.limit' THEN gauge.attributes:['limit.source']::STRING END),
  max(CASE WHEN name = 'app.container.memory.peak' THEN gauge.value END),
  max(CASE WHEN name = 'app.container.memory.limit' THEN gauge.value END),
  max(CASE WHEN name = 'app.container.memory.limit' THEN gauge.attributes:['limit.source']::STRING END),
  max(CASE WHEN name = 'app.container.cpu.utilization' THEN gauge.value END),
  max(CASE WHEN name = 'app.container.memory.utilization' THEN gauge.value END),
  max(CASE WHEN name = 'app.telemetry.collector.cpu' THEN gauge.value END)
FROM __CATALOG__.__SCHEMA__.__PREFIX__otel_metrics
WHERE name LIKE 'app.container.%' OR name = 'app.telemetry.collector.cpu'
GROUP BY ALL;

CREATE OR REPLACE VIEW __CATALOG__.__SCHEMA__.v_app_processes (
  minute COMMENT 'UTC minute', app COMMENT 'App service', instance_id COMMENT 'Container', worker_id COMMENT 'Worker lifetime',
  pid COMMENT 'Process identifier; scoped to container and worker', role COMMENT 'Bounded process role',
  processes COMMENT 'One per observed process', threads COMMENT 'Sampled thread count', rss_bytes COMMENT 'Resident memory, shared pages may be counted in multiple processes',
  cpu_cores COMMENT 'Sampled process CPU cores'
)
COMMENT 'Process tree owned by this worker, capped at 256 processes. No command lines or process environments are read.'
AS SELECT date_trunc('MINUTE', time), service_name, resource.attributes:['app.instance.id']::STRING,
  resource.attributes:['service.instance.id']::STRING,
  gauge.attributes:['process.pid']::BIGINT, gauge.attributes:['process.role']::STRING,
  max(CASE WHEN name = 'app.process.count' THEN gauge.value END),
  max(CASE WHEN name = 'app.process.threads' THEN gauge.value END),
  max(CASE WHEN name = 'app.process.memory.rss' THEN gauge.value END),
  avg(CASE WHEN name = 'app.process.cpu.usage' THEN gauge.value END)
FROM __CATALOG__.__SCHEMA__.__PREFIX__otel_metrics WHERE name LIKE 'app.process.%' GROUP BY ALL;

CREATE OR REPLACE VIEW __CATALOG__.__SCHEMA__.v_app_dependencies (
  minute COMMENT 'UTC minute', app COMMENT 'App service', environment COMMENT 'Environment',
  dependency COMMENT 'Bounded dependency category', operation COMMENT 'Static operation identifier', calls COMMENT 'Call count',
  errors COMMENT 'Failed calls', p50_ms COMMENT 'Approximate median latency', p95_ms COMMENT 'Approximate p95 latency', p99_ms COMMENT 'Approximate p99 latency'
)
COMMENT 'Explicit dependency spans; SQL warehouse, Lakebase, LLM, model serving, apps and jobs require wrapping their call sites.'
AS SELECT date_trunc('MINUTE', time), service_name, resource.attributes:['deployment.environment']::STRING,
  attributes:['app.dependency']::STRING, attributes:['app.operation']::STRING, count(*), count_if(attributes:['app.ok']::BOOLEAN = false),
  percentile_approx((end_time_unix_nano - start_time_unix_nano) / 1e6, 0.50),
  percentile_approx((end_time_unix_nano - start_time_unix_nano) / 1e6, 0.95),
  percentile_approx((end_time_unix_nano - start_time_unix_nano) / 1e6, 0.99)
FROM __CATALOG__.__SCHEMA__.__PREFIX__otel_spans
WHERE instrumentation_scope.name = 'app_telemetry' AND kind = 'SPAN_KIND_CLIENT' AND attributes:['app.dependency'] IS NOT NULL
GROUP BY ALL;

CREATE OR REPLACE VIEW __CATALOG__.__SCHEMA__.v_app_logs (
  ts COMMENT 'Log timestamp UTC', app COMMENT 'App service', environment COMMENT 'Environment',
  instance_id COMMENT 'Container', severity COMMENT 'OTel severity', body COMMENT 'Log body; native stdout may contain sensitive content, support access only',
  user_email COMMENT 'Email when supplied by instrumentation, support only', trace_id COMMENT 'Trace correlation ID',
  span_id COMMENT 'Span correlation ID', job_name COMMENT 'Explicitly instrumented job name', job_run_id COMMENT 'Explicitly instrumented job run'
)
COMMENT 'Support-only persistent native and package logs. No claim that every platform log includes request/user context.'
AS SELECT time, service_name, resource.attributes:['deployment.environment']::STRING,
  resource.attributes:['app.instance.id']::STRING, severity_text,
  CASE WHEN __CATALOG__.__SCHEMA__.app_can_see_users() THEN body::STRING END,
  CASE WHEN __CATALOG__.__SCHEMA__.app_can_see_users() THEN attributes:['enduser.id']::STRING END,
  trace_id, span_id, attributes:['job.name']::STRING, attributes:['job.run.id']::STRING
FROM __CATALOG__.__SCHEMA__.__PREFIX__otel_logs;

CREATE OR REPLACE VIEW __CATALOG__.__SCHEMA__.v_app_lifecycle (
  ts COMMENT 'Lifecycle timestamp UTC', app COMMENT 'App service', environment COMMENT 'Environment',
  instance_id COMMENT 'Container', worker_id COMMENT 'Worker lifetime', event COMMENT 'start or graceful stop; not proof of crash'
)
COMMENT 'Explicit lifecycle events. Unclean termination cannot flush a stop event.'
AS SELECT time, service_name, resource.attributes:['deployment.environment']::STRING,
  resource.attributes:['app.instance.id']::STRING, resource.attributes:['service.instance.id']::STRING,
  attributes:['lifecycle.event']::STRING
FROM __CATALOG__.__SCHEMA__.__PREFIX__otel_logs
WHERE instrumentation_scope.name = 'app_telemetry' AND attributes:['event.name']::STRING = 'app.lifecycle';

CREATE OR REPLACE VIEW __CATALOG__.__SCHEMA__.v_app_heartbeat_health (
  app COMMENT 'App service', environment COMMENT 'Environment', instance_id COMMENT 'Container', worker_id COMMENT 'Worker lifetime',
  last_heartbeat COMMENT 'Most recent exported heartbeat in last day', health COMMENT 'recent, stopped, or telemetry_gap; gap is not a verified crash reason'
)
COMMENT 'Candidate health signals only. Delays, scaling, planned shutdown and collector failures can all cause heartbeat gaps.'
AS WITH heartbeat AS (
  SELECT service_name AS app, resource.attributes:['deployment.environment']::STRING AS environment,
    resource.attributes:['app.instance.id']::STRING AS instance_id,
    resource.attributes:['service.instance.id']::STRING AS worker_id, max(time) AS last_heartbeat
  FROM __CATALOG__.__SCHEMA__.__PREFIX__otel_metrics
  WHERE name = 'app.heartbeat' AND time > current_timestamp() - INTERVAL 1 DAY GROUP BY ALL
), stops AS (
  SELECT app, worker_id, max(ts) AS stopped_at FROM __CATALOG__.__SCHEMA__.v_app_lifecycle WHERE event = 'stop' GROUP BY ALL
)
SELECT heartbeat.app, environment, instance_id, heartbeat.worker_id, last_heartbeat,
  CASE WHEN stopped_at >= last_heartbeat - INTERVAL 1 MINUTE THEN 'stopped'
       WHEN last_heartbeat < current_timestamp() - INTERVAL 3 MINUTES THEN 'telemetry_gap' ELSE 'recent' END
FROM heartbeat LEFT JOIN stops ON stops.app = heartbeat.app AND stops.worker_id = heartbeat.worker_id;
