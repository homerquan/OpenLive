from __future__ import annotations

import asyncio
import logging

from fastapi import FastAPI

from openlive.api.routes.http import build_http_router
from openlive.api.routes.live import build_live_router
from openlive.application.response_pipeline import ResponsePipeline
from openlive.infrastructure.config import get_settings
from openlive.infrastructure.logging import configure_logging
from openlive.infrastructure.model_backends.factory import build_model_bundle
from openlive.infrastructure.observability import MetricsMiddleware, OpenLiveMetrics
from openlive.infrastructure.store.in_memory import InMemorySessionStore


def create_app(settings=None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings)
    logger = logging.getLogger(__name__)

    metrics = OpenLiveMetrics()
    store = InMemorySessionStore()
    model_bundle = build_model_bundle(settings)
    response_pipeline = ResponsePipeline(settings, model_bundle)

    app = FastAPI(title="OpenLive", version="0.1.0")
    app.add_middleware(MetricsMiddleware, metrics=metrics)
    app.include_router(build_http_router(metrics, model_bundle))
    app.include_router(
        build_live_router(
            settings=settings,
            store=store,
            response_pipeline=response_pipeline,
            model_bundle=model_bundle,
            metrics=metrics,
        )
    )

    @app.on_event("startup")
    async def warmup_models() -> None:
        omni = model_bundle.omni
        if omni is None:
            return
        warmup = getattr(omni, "warmup_text", None)
        if not callable(warmup):
            return

        async def _runner() -> None:
            try:
                await warmup()
            except Exception:
                logger.exception("universal model warmup failed")

        asyncio.create_task(_runner())

    return app
