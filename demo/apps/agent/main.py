"""One React/Litestar app with a real Claude Agent SDK / Claude Code tool loop."""

import asyncio
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx
import session
from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ResultMessage,
    ToolUseBlock,
    query,
)
from databricks.sdk import WorkspaceClient
from litestar import Litestar, Request, get, post
from litestar.exceptions import HTTPException
from litestar.response import File, Response
from litestar.static_files import create_static_files_router
from opentelemetry import trace
from pydantic import BaseModel, Field
from telemetry_setup import TelemetryPlugin, telemetry

HERE = Path(__file__).parent
w = WorkspaceClient()
http = httpx.AsyncClient(timeout=90)
slots = asyncio.Semaphore(2)
cpu_available_at = 0.0
SYSTEM = (
    "You are TreatyBot, an assistant for synthetic reinsurance treaty questions. Always use the "
    "treaty MCP tools to look up facts; never guess. Cite treaty IDs such as T-102 next to figures. "
    "Be concise, at most five sentences or a short table. Say when a treaty does not exist. "
    "Do not use local files, shell or network tools."
)
REVIEW = (
    "Review a synthetic treaty answer. A treaty ID such as T-102 is a sufficient source citation "
    "for this demo; do not demand external documents or clause numbers. FLAG figures without "
    "a treaty ID, legal/investment advice or speculation. Otherwise PASS. "
    'Reply with one JSON object only, for example {"verdict":"PASS","issues":[]}. '
    "Allowed verdicts are PASS and FLAG. Do not escape the JSON object or wrap it in quotes."
)


def options(user_token: str) -> ClaudeAgentOptions:
    host = w.config.host.rstrip("/")
    if not host.startswith("https://"):
        host = "https://" + host
    return ClaudeAgentOptions(
        model=os.getenv("AGENT_MODEL", "databricks-claude-sonnet-5-5"),
        system_prompt=SYSTEM,
        tools=[],
        mcp_servers={"treaty": session.mcp_server("treaty", str(HERE / "mcp_server.py"))},
        allowed_tools=["mcp__treaty__list_treaties", "mcp__treaty__lookup_treaty"],
        max_turns=8,
        cwd="/tmp",
        stderr=lambda _: None,
        env={
            "ANTHROPIC_BASE_URL": host + "/serving-endpoints/anthropic",
            "ANTHROPIC_AUTH_TOKEN": w.config.authenticate()["Authorization"].removeprefix(
                "Bearer "
            ),
            "TREATYBOT_USER_TOKEN": user_token,
            "CLAUDE_CONFIG_DIR": "/tmp/app-treatybot-claude",
            "DISABLE_AUTOUPDATER": "1",
            "CLAUDE_CODE_USE_GATEWAY": "0",
            "ANTHROPIC_CUSTOM_HEADERS": "",
            **session.session_env(),
        },
    )


class AskIn(BaseModel):
    question: str = Field(min_length=1, max_length=2000)


async def review(question: str, answer: str) -> dict:
    model = os.getenv("REVIEWER_MODEL", "databricks-claude-haiku-5-5")
    with telemetry.dependency("model-serving", "generate"):
        response = await http.post(
            f"{w.config.host.rstrip('/')}/serving-endpoints/{model}/invocations",
            headers=w.config.authenticate(),
            json={
                "messages": [
                    {"role": "system", "content": REVIEW},
                    {"role": "user", "content": f"Question: {question}\nAnswer: {answer}"},
                ],
                "max_tokens": 600,
            },
        )
        response.raise_for_status()
        body = response.json()
        text = body["choices"][0]["message"]["content"]
        if isinstance(text, list):
            text = "".join(block.get("text", "") for block in text if isinstance(block, dict))
        try:
            candidate = text.strip()
            if candidate.startswith('"'):
                candidate = json.loads(candidate)
            candidate = candidate[candidate.index("{") : candidate.rindex("}") + 1]
            try:
                verdict = json.loads(candidate)
            except json.JSONDecodeError:
                verdict = json.loads(candidate.replace('\\"', '"'))
            if verdict.get("verdict") not in {"PASS", "FLAG"}:
                raise ValueError("Unknown verdict")
        except (ValueError, TypeError, AttributeError):
            verdict = {"verdict": "FLAG", "issues": ["Review format needs manual checking"]}
        return {**verdict, "model": model}


@get("/")
async def index() -> File:
    return File(
        HERE / "static/index.html", content_disposition_type="inline", media_type="text/html"
    )


@get("/health")
async def health() -> dict:
    return {"status": "ok", "topology": "single-app", "harness": "claude-agent-sdk"}


@get("/api/me")
async def me(request: Request) -> dict:
    return {"email": request.headers.get("x-forwarded-email")}


@get("/api/config")
async def config() -> dict:
    dashboard = os.getenv("OBSERVABILITY_DASHBOARD_URL", "")
    return {
        "demoControls": os.getenv("TREATYBOT_DEMO_ENDPOINTS") == "1",
        "links": [
            {"label": label, "url": dashboard or None}
            for label in ("Metrics dashboard", "Distributed traces", "Application logs")
        ],
    }


@post("/api/ask", status_code=200)
async def ask(data: AskIn, request: Request) -> dict:
    if not data.question.strip():
        raise HTTPException(status_code=400, detail="Question is required")
    user_token = request.headers.get("x-forwarded-access-token")
    if not user_token:
        raise HTTPException(status_code=401, detail="Enable user authorization with SQL scope")
    async with slots:
        started = time.perf_counter()
        answer, tools, result = "", [], None
        with telemetry.dependency("llm", "generate"):
            async for message in query(prompt=data.question, options=options(user_token)):
                if isinstance(message, AssistantMessage):
                    tools.extend(
                        block.name.removeprefix("mcp__treaty__")
                        for block in message.content
                        if isinstance(block, ToolUseBlock)
                    )
                elif isinstance(message, ResultMessage):
                    result, answer = message, message.result or ""
        agent_ms = round((time.perf_counter() - started) * 1000)
        failed = result is None or result.is_error or not answer
        if failed:
            raise HTTPException(
                status_code=502, detail="Agent did not complete; inspect the correlated trace"
            )
        review_started = time.perf_counter()
        verdict = await review(data.question, answer)
        # Business outcome: a FLAG can accompany HTTP 200, so it needs its own event.
        telemetry.event(
            "feature.completed", feature="compliance_review", ok=verdict["verdict"] == "PASS"
        )
        context = trace.get_current_span().get_span_context()
        return {
            "answer": answer,
            "review": verdict,
            "tools_used": tools,
            "turns": result.num_turns,
            "is_error": False,
            "trace_id": f"{context.trace_id:032x}",
            "timings_ms": {
                "agent": agent_ms,
                "review": round((time.perf_counter() - review_started) * 1000),
            },
        }


@post("/api/demo/cpu-load", status_code=200)
async def cpu_load(request: Request) -> dict:
    global cpu_available_at
    if os.getenv("TREATYBOT_DEMO_ENDPOINTS") != "1":
        raise HTTPException(status_code=404)
    if not request.headers.get("x-forwarded-access-token"):
        raise HTTPException(status_code=401)
    if time.monotonic() < cpu_available_at:
        raise HTTPException(status_code=429, detail="Wait for the CPU pulse to finish")
    cpu_available_at = time.monotonic() + 20
    code = "import time\nend=time.monotonic()+10\nwhile time.monotonic()<end: pass"
    process = subprocess.Popen([sys.executable, "-c", code], env={"PATH": os.getenv("PATH", "")})
    asyncio.create_task(asyncio.to_thread(process.wait))
    return {"ok": True, "seconds": 10, "workers": 1}


@post("/api/demo/error")
async def simulated_error(request: Request) -> dict:
    if os.getenv("TREATYBOT_DEMO_ENDPOINTS") != "1":
        raise HTTPException(status_code=404)
    if not request.headers.get("x-forwarded-access-token"):
        raise HTTPException(status_code=401)
    raise HTTPException(status_code=500, detail="Controlled demo failure")


async def shutdown() -> None:
    await http.aclose()


def safe_error(request: Request, error: Exception) -> Response:
    # The plugin records request.failed. Return only the safe exception type here.
    error_type = type(error).__name__
    return Response({"error": "Agent execution failed", "error_type": error_type}, status_code=500)


routes = [index, health, me, config, ask, cpu_load, simulated_error]
if (HERE / "static/assets").exists():
    routes.append(create_static_files_router(path="/assets", directories=[HERE / "static/assets"]))
app = Litestar(
    routes,
    plugins=[TelemetryPlugin(telemetry)],
    on_shutdown=[shutdown],
    request_max_body_size=32768,
    openapi_config=None,
    exception_handlers={Exception: safe_error},
)
