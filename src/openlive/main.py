from __future__ import annotations

import argparse
import os
from collections.abc import Sequence

import uvicorn

from openlive.api.app import create_app
from openlive.infrastructure.config import get_settings


def run(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Run the OpenLive API server.")
    parser.add_argument(
        "--mode",
        choices=("standard", "universal"),
        help="Runtime mode. 'standard' uses separate STT/vision/reasoning/TTS services; "
        "'universal' uses a single Qwen3-Omni runtime for multimodal inference.",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.mode:
        os.environ["OPENLIVE_RUNTIME_MODE"] = args.mode

    get_settings.cache_clear()
    settings = get_settings()
    uvicorn.run(
        "openlive.main:create_app",
        host=settings.host,
        port=settings.port,
        reload=settings.reload,
        factory=True,
    )
