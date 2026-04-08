from __future__ import annotations

from openlive.application.contracts import ModelBundle
from openlive.infrastructure.config import Settings
from openlive.infrastructure.model_backends.faster_whisper_backend import FasterWhisperSpeechToTextService
from openlive.infrastructure.model_backends.mock import (
    MockReasoningService,
    MockSpeechToTextService,
    MockTextToSpeechService,
    MockVisionService,
)
from openlive.infrastructure.model_backends.qwen_omni_backend import QwenOmniService, QwenOmniSpeechToTextService, QwenOmniUniversalRuntime
from openlive.infrastructure.model_backends.transformers_vision_backend import TransformersImageToTextVisionService


def build_speech_to_text_service(settings: Settings):
    if settings.stt_provider == "mock":
        return MockSpeechToTextService()
    if settings.stt_provider == "faster_whisper":
        return FasterWhisperSpeechToTextService(settings)
    raise ValueError(
        f"Unsupported STT provider '{settings.stt_provider}'. "
        "Supported providers: 'mock', 'faster_whisper'."
    )


def build_vision_service(settings: Settings):
    if settings.vision_provider == "mock":
        return MockVisionService()
    if settings.vision_provider == "transformers_image_to_text":
        return TransformersImageToTextVisionService(settings)
    raise ValueError(
        f"Unsupported vision provider '{settings.vision_provider}'. "
        "Supported providers: 'mock', 'transformers_image_to_text'."
    )


def build_model_bundle(settings: Settings) -> ModelBundle:
    if settings.runtime_mode == "universal":
        runtime = QwenOmniUniversalRuntime(settings)
        return ModelBundle(
            speech_to_text=QwenOmniSpeechToTextService(runtime),
            vision=MockVisionService(),
            reasoning=MockReasoningService(settings.response_chunk_chars),
            text_to_speech=MockTextToSpeechService(),
            omni=QwenOmniService(runtime),
            readiness_probe=lambda: runtime.is_ready(),
        )

    if settings.backend_provider != "mock":
        raise ValueError(
            f"Unsupported backend provider '{settings.backend_provider}'. "
            "Only 'mock' is implemented in this reference service."
        )

    speech_to_text = build_speech_to_text_service(settings)
    vision = build_vision_service(settings)
    reasoning = MockReasoningService(settings.response_chunk_chars)
    text_to_speech = MockTextToSpeechService()
    return ModelBundle(
        speech_to_text=speech_to_text,
        vision=vision,
        reasoning=reasoning,
        text_to_speech=text_to_speech,
        readiness_probe=lambda: all(
            _component_ready(component)
            for component in (speech_to_text, vision, reasoning, text_to_speech)
        ),
    )


def _component_ready(component) -> bool:
    readiness = getattr(component, "is_ready", None)
    if callable(readiness):
        return bool(readiness())
    return True
