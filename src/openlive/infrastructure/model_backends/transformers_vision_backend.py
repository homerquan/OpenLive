from __future__ import annotations

import asyncio
import importlib
from io import BytesIO
from typing import Any

from openlive.application.contracts import VisionService
from openlive.infrastructure.config import Settings


class TransformersImageToTextVisionService(VisionService):
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._pipeline = None

    def is_ready(self) -> bool:
        return self._pipeline is not None

    async def describe(self, image_bytes: bytes, mime_type: str) -> str:
        del mime_type
        if not image_bytes:
            return ""
        return await asyncio.to_thread(self._describe_sync, image_bytes)

    def _describe_sync(self, image_bytes: bytes) -> str:
        image = self._load_image(image_bytes)
        pipeline = self._get_pipeline()
        result = pipeline(
            image,
            max_new_tokens=self._settings.image_to_text_max_new_tokens,
        )
        if isinstance(result, list) and result:
            first = result[0]
            if isinstance(first, dict):
                return str(first.get("generated_text", "")).strip()
        return str(result).strip()

    def _get_pipeline(self):
        if self._pipeline is not None:
            return self._pipeline

        try:
            pil_image = importlib.import_module("PIL.Image")
            transformers = importlib.import_module("transformers")
        except ImportError as exc:  # pragma: no cover - optional dependency path
            raise RuntimeError(
                "Vision dependencies are not installed. Install with `pip install -e '.[vision]'`."
            ) from exc

        device = self._resolve_device()
        self._image_module = pil_image
        self._pipeline = transformers.pipeline(
            task="image-to-text",
            model=self._settings.image_to_text_model_id,
            device=device,
        )
        return self._pipeline

    def _load_image(self, image_bytes: bytes):
        if not hasattr(self, "_image_module"):
            self._get_pipeline()
        image = self._image_module.open(BytesIO(image_bytes))
        return image.convert("RGB")

    def _resolve_device(self) -> int:
        if self._settings.image_to_text_device == "cpu":
            return -1

        if self._settings.image_to_text_device == "cuda":
            try:
                torch = importlib.import_module("torch")
            except ImportError as exc:  # pragma: no cover
                raise RuntimeError(
                    "torch is required for CUDA vision inference."
                ) from exc

            if not torch.cuda.is_available():
                raise RuntimeError("CUDA vision device requested but torch.cuda.is_available() is false.")
            return 0

        raise RuntimeError(
            f"Unsupported image-to-text device '{self._settings.image_to_text_device}'. "
            "Use 'cpu' or 'cuda'."
        )
