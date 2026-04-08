from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field

from openlive.domain.models import AudioTurn, ConversationItem, ImageFrame


@dataclass(slots=True)
class ImageFrameContext:
    timestamp_ms: int
    mime_type: str
    summary: str


@dataclass(slots=True)
class MultimodalContext:
    session_instructions: str
    response_instructions: str | None
    conversation: list[ConversationItem]
    latest_image: ImageFrame | None
    latest_image_summary: str | None = None
    recent_image_contexts: list[ImageFrameContext] | None = None
    recent_images: list[ImageFrame] | None = None
    recent_audio_turns: list[AudioTurn] | None = None


class SpeechToTextService(ABC):
    @abstractmethod
    async def transcribe(self, audio_bytes: bytes, sample_rate_hz: int) -> str:
        raise NotImplementedError


class VisionService(ABC):
    @abstractmethod
    async def describe(self, image_bytes: bytes, mime_type: str) -> str:
        raise NotImplementedError


class ReasoningService(ABC):
    @abstractmethod
    async def stream_response(self, context: MultimodalContext) -> tuple[str, list[str]]:
        raise NotImplementedError


class TextToSpeechService(ABC):
    @abstractmethod
    async def synthesize_stream(self, text: str, sample_rate_hz: int) -> list[bytes]:
        raise NotImplementedError


@dataclass(slots=True)
class OmniResponse:
    text: str
    text_deltas: list[str]
    audio_chunks: list[bytes] = field(default_factory=list)


class OmniService(ABC):
    @abstractmethod
    async def generate(
        self,
        context: MultimodalContext,
        modalities: list[str],
        sample_rate_hz: int,
        max_output_tokens: int,
        temperature: float,
    ) -> OmniResponse:
        raise NotImplementedError


@dataclass(slots=True)
class ModelBundle:
    speech_to_text: SpeechToTextService
    vision: VisionService
    reasoning: ReasoningService
    text_to_speech: TextToSpeechService
    omni: OmniService | None = None
    readiness_probe: Callable[[], bool] = lambda: True

    def model_ready(self) -> bool:
        return self.readiness_probe()
