# One-app reference demo

Follow the repository's **[step-by-step demo setup and walkthrough](../README.md#run-the-reference-demo)** for prerequisites, building, configuration, grants, deployment, a sample question, and Unity Catalog verification queries.

The demo serves React from Litestar. The real Claude Agent SDK harness launches FastMCP SQL tools, then an inline model call reviews the answer. All treaty records are synthetic. No separate Node service is deployed.

## Code walkthrough

| File | What to inspect |
| --- | --- |
| `apps/agent/telemetry.yaml` | Privacy policy, two-second resource sampling, ten-second metric export, browser allowlists, and automatic route features/counters/events. |
| `apps/agent/telemetry_setup.py` | Shared runtime and Litestar plugin; the wheel parses YAML. |
| `apps/agent/main.py` | App routes, Claude harness and review call, explicit dependency timings and separate review outcome. |
| `apps/agent/session.py` | Trace context propagated into the Claude/MCP subprocess environment. |
| `apps/agent/mcp_server.py` | User-authorized SQL tools and explicit `sql-warehouse.query` span. |
| `apps/ui/src/main.jsx` | Requirements-first UI and a small explicit browser event relay. For the reusable React client, see `packages/react` at repository root. |

The CPU/error endpoints are demonstration controls. Ordinary CPU/memory collection comes from the wheel and needs no load-generation endpoint. Disable the controls outside demonstrations.

The deployment template does not create an AI/BI dashboard. Verify with the README's SQL queries, then build a dashboard from the analytics views if needed.
