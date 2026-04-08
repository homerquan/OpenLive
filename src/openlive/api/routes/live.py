from __future__ import annotations

import json
import logging
from collections.abc import Awaitable, Callable

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from openlive.application.live_session import LiveSessionService
from openlive.application.response_pipeline import ResponsePipeline
from openlive.domain.errors import ProtocolError, UnauthorizedError
from openlive.domain.models import EventEnvelope
from openlive.infrastructure.config import Settings
from openlive.infrastructure.observability import OpenLiveMetrics
from openlive.infrastructure.runtime import utc_timestamp_ms
from openlive.infrastructure.store.in_memory import InMemorySessionStore


def build_live_router(
    settings: Settings,
    store: InMemorySessionStore,
    response_pipeline: ResponsePipeline,
    model_bundle,
    metrics: OpenLiveMetrics,
) -> APIRouter:
    router = APIRouter()
    logger = logging.getLogger(__name__)

    @router.websocket("/v1beta/live")
    async def live_endpoint(websocket: WebSocket) -> None:
        service = LiveSessionService(
            settings=settings,
            store=store,
            model_bundle=model_bundle,
            response_pipeline=response_pipeline,
            metrics=metrics,
            requested_model=websocket.query_params.get("model"),
        )
        try:
            service.authorize(websocket.headers.get("authorization"))
        except UnauthorizedError:
            await websocket.close(code=4401)
            return

        await websocket.accept()
        metrics.websocket_connections.inc()

        async def emit(event: EventEnvelope) -> None:
            metrics.websocket_events_total.labels("out", event.type).inc()
            await websocket.send_json(event.model_dump(exclude_none=True))

        try:
            while True:
                raw = await websocket.receive_text()
                try:
                    payload = json.loads(raw)
                except json.JSONDecodeError:
                    metrics.protocol_errors_total.labels("invalid_payload").inc()
                    await emit(
                        EventEnvelope(
                            type="error",
                            timestamp_ms=utc_timestamp_ms(),
                            data={
                                "code": "invalid_payload",
                                "message": "Messages must be valid JSON.",
                                "fatal": False,
                            },
                        )
                    )
                    continue
                try:
                    await service.handle_event(payload, emit)
                except ProtocolError as exc:
                    metrics.protocol_errors_total.labels(exc.code).inc()
                    await emit(
                        EventEnvelope(
                            type="error",
                            timestamp_ms=utc_timestamp_ms(),
                            data={
                                "code": exc.code,
                                "message": exc.message,
                                "fatal": exc.fatal,
                            },
                        )
                    )
                    if exc.fatal:
                        await websocket.close(code=1011)
                        break
        except WebSocketDisconnect:
            logger.info("websocket disconnected")
        finally:
            metrics.websocket_connections.dec()
            await service.close()

    return router
