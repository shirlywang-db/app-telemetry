"""Explicit Litestar plugin without monkey-patching or raw URL capture."""

from __future__ import annotations

import time

from litestar import Litestar, Request, post
from litestar.config.app import AppConfig
from litestar.exceptions import HTTPException
from litestar.plugins import InitPluginProtocol
from opentelemetry.propagators.textmap import default_getter
from opentelemetry.trace import SpanKind, StatusCode
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

from .browser import accept_browser_events
from .config import TelemetryConfig
from .context import current_user, user_from_headers
from .telemetry import Telemetry


class TelemetryMiddleware:
    def __init__(self, app, telemetry: Telemetry):
        self.app = app
        self.telemetry = telemetry

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        telemetry = self.telemetry
        config = telemetry.config
        headers = {
            key.decode("latin-1").lower(): value.decode("latin-1")
            for key, value in scope.get("headers", [])
        }
        token = current_user.set(user_from_headers(headers, config))
        try:
            if scope.get("path") in (*config.excluded_routes, config.browser_path):
                return await self.app(scope, receive, send)
            method = scope.get("method", "OTHER")
            if method not in {
                "GET",
                "POST",
                "PUT",
                "PATCH",
                "DELETE",
                "HEAD",
                "OPTIONS",
                "TRACE",
                "CONNECT",
            }:
                method = "OTHER"
            active_attributes = {"http.request.method": method}

            def route_attributes():
                handler = scope.get("route_handler")
                candidate = (getattr(handler, "opt", {}) or {}).get("feature")
                rule = next(
                    (
                        r
                        for r in config.routes
                        if r.route == f"{method} {scope.get('path_template')}"
                    ),
                    None,
                )
                if rule:
                    candidate = rule.feature
                return {
                    **active_attributes,
                    "http.route": scope.get("path_template") or "unmatched",
                    "app.feature": candidate if candidate in config.features else "other",
                }

            parent = TraceContextTextMapPropagator().extract(headers, getter=default_getter)
            started = time.perf_counter()
            status = 500
            telemetry.request_started(active_attributes)
            with telemetry.tracer.start_as_current_span(
                method,
                context=parent,
                kind=SpanKind.SERVER,
                attributes={**active_attributes, **(current_user.get() or {})},
                record_exception=False,
                set_status_on_exception=False,
            ) as span:

                async def observed_send(message):
                    nonlocal status
                    if message["type"] == "http.response.start":
                        status = message["status"]
                        span_context = span.get_span_context()
                        response_headers = list(message.get("headers", []))
                        response_headers.append(
                            (b"x-app-trace-id", f"{span_context.trace_id:032x}".encode())
                        )
                        message = {**message, "headers": response_headers}
                    await send(message)

                try:
                    await self.app(scope, receive, observed_send)
                finally:
                    elapsed = time.perf_counter() - started
                    attributes = route_attributes()
                    span.set_attributes(attributes)
                    span.update_name(f"{method} {attributes['http.route']}")
                    span.set_attribute("http.response.status_code", status)
                    if status >= 500:
                        span.set_status(StatusCode.ERROR)
                        telemetry._emit(
                            "request.failed",
                            {
                                "event.name": "request.failed",
                                **attributes,
                                "http.response.status_code": status,
                            },
                            error=True,
                        )
                    telemetry.request_finished(active_attributes)
                    finished = {**attributes, "http.response.status_code": status}
                    telemetry.requests.add(1, finished)
                    telemetry.duration.record(elapsed, finished)
                    rule = next(
                        (
                            r
                            for r in config.routes
                            if r.route == f"{method} {attributes['http.route']}"
                        ),
                        None,
                    )
                    if rule:
                        ok = 200 <= status < 400
                        if rule.counter:
                            telemetry.record(rule.counter, 1, outcome="ok" if ok else "error")
                        if rule.event:
                            telemetry.event(rule.event, feature=rule.feature, ok=ok)
        finally:
            current_user.reset(token)


class TelemetryPlugin(InitPluginProtocol):
    def __init__(self, telemetry: Telemetry):
        self.telemetry = telemetry

    @classmethod
    def from_file(cls, path="telemetry.yaml", *, config_overrides=None, **providers):
        config = TelemetryConfig.from_file(path, **(config_overrides or {}))
        return cls(Telemetry(config, **providers))

    def on_app_init(self, app_config: AppConfig) -> AppConfig:
        telemetry = self.telemetry

        def startup(app: Litestar) -> None:
            telemetry.start()
            if not isinstance(app.asgi_handler, TelemetryMiddleware):
                app.asgi_handler = TelemetryMiddleware(app.asgi_handler, telemetry)

        app_config.on_startup.insert(0, startup)
        app_config.on_shutdown.append(telemetry.shutdown)
        if telemetry.config.enable_browser_relay:

            @post(
                telemetry.config.browser_path,
                status_code=202,
                request_max_body_size=32768,
                include_in_schema=False,
            )
            async def browser_relay(request: Request) -> dict[str, int]:
                if request.headers.get("origin") not in telemetry.config.browser_origins:
                    raise HTTPException(status_code=403, detail="Origin not permitted")
                if request.headers.get("sec-fetch-site") not in {None, "same-origin"}:
                    raise HTTPException(
                        status_code=403, detail="Cross-site telemetry is not permitted"
                    )
                if not current_user.get():
                    raise HTTPException(
                        status_code=401, detail="Authenticated proxy identity required"
                    )
                if (
                    request.headers.get("content-type", "").split(";", 1)[0].strip()
                    != "application/json"
                ):
                    raise HTTPException(status_code=415, detail="JSON required")
                try:
                    payload = await request.json()
                    accepted = accept_browser_events(telemetry, payload)
                except (ValueError, TypeError, KeyError):
                    raise HTTPException(status_code=400, detail="Invalid telemetry batch") from None
                return {"accepted": accepted}

            app_config.route_handlers.append(browser_relay)
        return app_config
