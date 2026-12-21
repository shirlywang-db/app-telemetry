import {createContext, useContext, useEffect, useRef} from "react";
import type {ReactNode} from "react";
import type {BrowserTelemetry} from "./client.js";

export {createTelemetry, createTraceparent} from "./client.js";
export type {BrowserTelemetry, EventOptions, TelemetryOptions} from "./client.js";

const TelemetryContext = createContext<BrowserTelemetry | null>(null);

export function TelemetryProvider({client, children}: {client: BrowserTelemetry; children: ReactNode}) {
  return <TelemetryContext.Provider value={client}>{children}</TelemetryContext.Provider>;
}

export function useTelemetry(): BrowserTelemetry {
  const client = useContext(TelemetryContext);
  if (!client) throw new Error("useTelemetry requires a TelemetryProvider");
  return client;
}

export function usePageView(page: string): void {
  const client = useTelemetry();
  const last = useRef<{client: BrowserTelemetry; page: string} | null>(null);
  useEffect(() => {
    if (last.current?.client === client && last.current.page === page) return;
    client.track("page_view", {page, duration_ms: Math.min(performance.now(), 300000)});
    last.current = {client, page};
  }, [client, page]);
}
