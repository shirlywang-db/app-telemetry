"""FastMCP tool server (stdio), launched by the Claude CLI as a separate process.

Queries run ON BEHALF OF THE USER: the agent passes the user's forwarded OAuth token in
the process environment (TREATYBOT_USER_TOKEN) — never on the command line — so Unity
Catalog permissions (grants, row filters, column masks) apply per user.

Telemetry: explicit dependency spans use the inherited parent trace and pseudonymous user key.
No query text, tool arguments, result rows or readable user identity is exported by the helper.
"""

import atexit
import os

from databricks.sdk import WorkspaceClient
from databricks.sdk.service.sql import StatementParameterListItem
from fastmcp import FastMCP
from opentelemetry import context
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
from telemetry_setup import telemetry

from app_telemetry.context import current_user

telemetry.start()
atexit.register(telemetry.shutdown)
context.attach(
    TraceContextTextMapPropagator().extract(
        {"traceparent": os.getenv("APP_TELEMETRY_PARENT_TRACEPARENT", "")}
    )
)
if os.getenv("APP_TELEMETRY_SESSION_USER_KEY"):
    current_user.set({"enduser.key": os.environ["APP_TELEMETRY_SESSION_USER_KEY"]})

TABLE = os.environ.get("TREATY_TABLE", "YOUR_CATALOG.observability.treatybot_treaties")
WAREHOUSE_ID = os.environ["DATABRICKS_WAREHOUSE_ID"]

mcp = FastMCP("treaty")
_w = WorkspaceClient(
    host=os.environ["DATABRICKS_HOST"], token=os.environ["TREATYBOT_USER_TOKEN"], auth_type="pat"
)


def _sql(statement: str, params: dict[str, str] | None = None) -> list[dict]:
    with telemetry.dependency("sql-warehouse", "query"):
        res = _w.statement_execution.execute_statement(
            statement=statement,
            warehouse_id=WAREHOUSE_ID,
            parameters=[
                StatementParameterListItem(name=k, value=v) for k, v in (params or {}).items()
            ],
            wait_timeout="30s",
        )
    if res.status.state.value != "SUCCEEDED":
        raise RuntimeError(
            f"SQL failed: {res.status.error.message if res.status.error else res.status.state}"
        )
    cols = [c.name for c in res.manifest.schema.columns]
    return [dict(zip(cols, row)) for row in (res.result.data_array or [])]


@mcp.tool
def list_treaties(cedent: str = "", region: str = "") -> list[dict]:
    """List treaties (id, cedent, region, type, line of business). Optional filters: cedent name substring, region (Americas/EMEA/APAC)."""
    return _sql(
        f"SELECT treaty_id, cedent, region, treaty_type, line_of_business FROM {TABLE} "
        "WHERE (:cedent = '' OR lower(cedent) LIKE concat('%', lower(:cedent), '%')) "
        "AND (:region = '' OR lower(region) = lower(:region)) ORDER BY treaty_id",
        {"cedent": cedent, "region": region},
    )


@mcp.tool
def lookup_treaty(treaty_id: str) -> dict:
    """Full terms for one treaty: dates, retention, limit, quota share, commission, recapture, governing law, arbitration, notes."""
    rows = _sql(f"SELECT * FROM {TABLE} WHERE treaty_id = upper(:id)", {"id": treaty_id.strip()})
    return rows[0] if rows else {"error": f"Treaty {treaty_id} not found"}


if __name__ == "__main__":
    mcp.run(show_banner=False)  # stdio
