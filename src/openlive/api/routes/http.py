from __future__ import annotations

from fastapi import APIRouter

from openlive.application.contracts import ModelBundle
from openlive.infrastructure.observability import OpenLiveMetrics, metrics_response


def build_http_router(metrics: OpenLiveMetrics, model_bundle: ModelBundle) -> APIRouter:
    router = APIRouter()

    @router.get("/healthz")
    async def healthz() -> dict[str, str | bool]:
        return {"status": "ok", "model_ready": model_bundle.model_ready()}

    @router.get("/readyz")
    async def readyz() -> dict[str, str | bool]:
        return {"status": "ready", "model_ready": model_bundle.model_ready()}

    @router.get("/metrics")
    async def metrics_endpoint():
        return metrics_response(metrics)

    return router
