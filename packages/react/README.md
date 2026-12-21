# @app-telemetry/app-telemetry-react

Typed, bounded, same-origin telemetry relay. The browser holds **no Databricks credentials**.
The Litestar backend validates events and emits OTel spans/metrics to the native Apps collector.

```tsx
import {createTelemetry, createTraceparent, TelemetryProvider, useTelemetry, usePageView} from '@app-telemetry/app-telemetry-react';

const client = createTelemetry({pages: ['home', 'review']});

function Review() {
  const telemetry = useTelemetry();
  usePageView('review');
  async function submit() {
    const traceparent = createTraceparent();
    const started = performance.now();
    const response = await fetch('/api/review', {method: 'POST', headers: {traceparent}});
    telemetry.track('feature_used', {
      page: 'review', ok: response.ok, traceparent,
      duration_ms: Math.min(performance.now() - started, 300000),
    });
  }
  return <button onClick={submit}>Review</button>;
}

export const App = () => <TelemetryProvider client={client}><Review /></TelemetryProvider>;
```

Configure matching backend `browser_pages`, `browser_events` and exact `browser_origins`.
Enable `APP_TELEMETRY_TRUST_PROXY_HEADERS` only behind the authenticated Databricks ingress. Local relay
requests are rejected without authenticated proxy identity; console mode does not bypass auth.

For JS errors, attach your own `error` / `unhandledrejection` listeners that call
`track('js_error', {page: 'home', ok: false})`. Do **not** forward the message, stack, URL or reason.
`web_vital` is an available numeric-duration event, not a full Web Vitals SDK; no automatic DOM,
click text, route, URL, payload, console or error-message capture is performed.

At most 100 events queue in memory, 20 per batch; default flush interval 5 seconds, network
timeout 5 seconds. No retries, persistence or exactly-once guarantees. Failed batches increase
`client.dropped`; telemetry never blocks the original API request. `pagehide` attempts one final
keepalive batch, not a delivery guarantee. Before teardown use `await client.flush()` and
`client.dispose()`; `dispose` discards remaining events. Create the client once outside React's
render path. The provider does not own its lifecycle; `usePageView` deduplicates StrictMode effect
replays but not genuine remounts. Browser events are untrusted analytics, not audit/billing facts.

Use the `./core` export without React. Build with `npm ci && npm test && npm pack`.
The trace helper creates a correlation parent; it does not export a complete browser span tree.
Initialize the client only in a browser entry point, not per SSR request or inside render.
