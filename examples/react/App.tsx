import {createTelemetry, createTraceparent, TelemetryProvider, usePageView, useTelemetry} from '@app-telemetry/app-telemetry-react';

const client = createTelemetry({pages: ['home', 'review']});

function Review() {
  usePageView('review');
  const telemetry = useTelemetry();

  async function review() {
    const traceparent = createTraceparent();
    const started = performance.now();
    let ok = false;
    try {
      const response = await fetch('/api/review', {method: 'POST', headers: {traceparent}});
      ok = response.ok;
    } finally {
      telemetry.track('feature_used', {page: 'review', traceparent, ok, duration_ms: Math.min(performance.now() - started, 300000)});
    }
  }

  return <button onClick={() => { void review().catch(() => {}); }}>Run review</button>;
}

export default function App() {
  return <TelemetryProvider client={client}><Review /></TelemetryProvider>;
}
