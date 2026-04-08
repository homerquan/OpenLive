from __future__ import annotations

import time
from collections.abc import Awaitable, Callable

from fastapi import Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Counter, Gauge, Histogram, generate_latest
from starlette.middleware.base import BaseHTTPMiddleware


class OpenLiveMetrics:
    def __init__(self) -> None:
        self.registry = CollectorRegistry(auto_describe=True)
        self.http_requests_total = Counter(
            "openlive_http_requests_total",
            "Total HTTP requests.",
            ["method", "path", "status_code"],
            registry=self.registry,
        )
        self.http_request_duration_seconds = Histogram(
            "openlive_http_request_duration_seconds",
            "HTTP request latency.",
            ["method", "path"],
            registry=self.registry,
        )
        self.websocket_connections = Gauge(
            "openlive_websocket_connections",
            "Active websocket connections.",
            registry=self.registry,
        )
        self.websocket_events_total = Counter(
            "openlive_websocket_events_total",
            "Total websocket events handled.",
            ["direction", "event_type"],
            registry=self.registry,
        )
        self.responses_total = Counter(
            "openlive_responses_total",
            "Total response lifecycle events.",
            ["status"],
            registry=self.registry,
        )
        self.protocol_errors_total = Counter(
            "openlive_protocol_errors_total",
            "Total protocol errors emitted.",
            ["code"],
            registry=self.registry,
        )

    def render(self) -> bytes:
        return generate_latest(self.registry)


class MetricsMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, metrics: OpenLiveMetrics) -> None:
        super().__init__(app)
        self.metrics = metrics

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        started = time.perf_counter()
        response = await call_next(request)
        elapsed = time.perf_counter() - started
        path = request.url.path
        self.metrics.http_requests_total.labels(
            request.method, path, str(response.status_code)
        ).inc()
        self.metrics.http_request_duration_seconds.labels(
            request.method, path
        ).observe(elapsed)
        return response


def metrics_response(metrics: OpenLiveMetrics) -> Response:
    return Response(content=metrics.render(), media_type=CONTENT_TYPE_LATEST)
