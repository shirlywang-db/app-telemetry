export interface EventOptions {
  page: string;
  duration_ms?: number;
  ok?: boolean;
  traceparent?: string;
}

export interface TelemetryOptions {
  events?: readonly string[];
  pages: readonly string[];
  endpoint?: string;
  flushIntervalMs?: number;
  maxQueue?: number;
}

export interface BrowserTelemetry {
  track(name: string, options: EventOptions): void;
  flush(): Promise<void>;
  dispose(): void;
  readonly dropped: number;
}

const identifier = /^[A-Za-z][A-Za-z0-9_.:-]{0,79}$/;
const parentPattern = /^00-(?!0{32})[0-9a-f]{32}-(?!0{16})[0-9a-f]{16}-0[01]$/;

export function createTraceparent(): string {
  const hex = (size: number) => {
    const bytes = new Uint8Array(size);
    globalThis.crypto.getRandomValues(bytes);
    if (bytes.every((value) => value === 0)) bytes[size - 1] = 1;
    return Array.from(bytes, (value) => value.toString(16).padStart(2, "0")).join("");
  };
  return `00-${hex(16)}-${hex(8)}-01`;
}

export function createTelemetry(options: TelemetryOptions): BrowserTelemetry {
  const endpoint = options.endpoint ?? "/api/telemetry";
  if (!/^\/[A-Za-z0-9/_-]+$/.test(endpoint) || endpoint.startsWith("//")) {
    throw new Error("Telemetry endpoint must be a static same-origin path");
  }
  const events = new Set(options.events ?? ["page_view", "feature_used", "js_error", "web_vital"]);
  const pages = new Set(options.pages);
  for (const values of [events, pages]) {
    if (values.size === 0 || values.size > 100 || [...values].some((value) => !identifier.test(value))) {
      throw new Error("Configure 1-100 static event/page identifiers");
    }
  }
  const maxQueue = options.maxQueue ?? 100;
  const interval = options.flushIntervalMs ?? 5000;
  if (!Number.isInteger(maxQueue) || maxQueue < 1 || maxQueue > 100 || !Number.isFinite(interval) || interval < 1000 || interval > 60000) {
    throw new Error("Queue must be 1-100 and interval 1000-60000 milliseconds");
  }
  let queue: Array<{name: string} & EventOptions> = [];
  let inFlight: Promise<void> | undefined;
  let disposed = false;
  let dropped = 0;
  const flush = (): Promise<void> => {
    if (inFlight) return inFlight;
    if (!queue.length) return Promise.resolve();
    const batch = queue.splice(0, 20);
    inFlight = (async () => {
      try {
        const response = await globalThis.fetch(endpoint, {
          method: "POST",
          credentials: "same-origin",
          headers: {"content-type": "application/json"},
          body: JSON.stringify({events: batch}),
          keepalive: true,
          redirect: "error",
          signal: AbortSignal.timeout(5000),
        });
        if (!response.ok) dropped += batch.length;
      } catch {
        dropped += batch.length;
      }
    })().finally(() => { inFlight = undefined; });
    return inFlight;
  };
  const timer = setInterval(() => { void flush(); }, interval);
  const pagehide = () => { void flush(); };
  if (typeof window !== "undefined") window.addEventListener("pagehide", pagehide);
  return {
    get dropped() { return dropped; },
    track(name, event) {
      if (disposed) return;
      if (Object.keys(event).some((key) => !["page", "duration_ms", "ok", "traceparent"].includes(key))) {
        throw new Error("Only static identifiers, durations, outcomes and trace context are accepted");
      }
      if (!events.has(name) || !pages.has(event.page)) throw new Error("Unknown event or page");
      if (event.duration_ms !== undefined && (typeof event.duration_ms !== "number" || !Number.isFinite(event.duration_ms) || event.duration_ms < 0 || event.duration_ms > 300000)) {
        throw new Error("Invalid event duration");
      }
      if (event.ok !== undefined && typeof event.ok !== "boolean") throw new Error("Invalid outcome");
      if (event.traceparent !== undefined && !parentPattern.test(event.traceparent)) throw new Error("Invalid traceparent");
      if (queue.length >= maxQueue) { dropped++; return; }
      queue.push({name, ...event});
    },
    flush,
    dispose() {
      if (disposed) return;
      disposed = true;
      clearInterval(timer);
      if (typeof window !== "undefined") window.removeEventListener("pagehide", pagehide);
      dropped += queue.length;
      queue = [];
    },
  };
}
