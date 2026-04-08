from __future__ import annotations

import asyncio
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class AudioFormat(BaseModel):
    encoding: str = "pcm_s16le"
    sample_rate_hz: int
    channels: int = 1


class VoiceConfig(BaseModel):
    name: str = "default"


class GenerationConfig(BaseModel):
    modalities: list[str] = Field(default_factory=lambda: ["audio", "text"])
    temperature: float = 0.7
    max_output_tokens: int = 512


class TranscriptionConfig(BaseModel):
    input_audio: bool = True
    output_audio: bool = True


class TurnDetectionConfig(BaseModel):
    mode: Literal["auto", "manual"] = "auto"
    silence_duration_ms: int = 700
    prefix_padding_ms: int = 300


class ToolDefinition(BaseModel):
    name: str
    description: str | None = None
    parameters: dict[str, Any] = Field(default_factory=dict)


class SessionConfig(BaseModel):
    model_config = ConfigDict(extra="allow")

    model: str
    instructions: str = (
        "You are a live visual assistant for a demo. Answer customer questions about "
        "what you see in the incoming camera feed and any recent audio context. Be "
        "clear, concise, and grounded in the visible scene."
    )
    voice: VoiceConfig = Field(default_factory=VoiceConfig)
    audio: dict[str, AudioFormat]
    generation: GenerationConfig = Field(default_factory=GenerationConfig)
    transcription: TranscriptionConfig = Field(default_factory=TranscriptionConfig)
    turn_detection: TurnDetectionConfig = Field(default_factory=TurnDetectionConfig)
    tools: list[ToolDefinition] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ImagePayload(BaseModel):
    mime_type: str = "image/jpeg"
    data: str


class ContentPart(BaseModel):
    type: str
    text: str | None = None
    audio: str | None = None
    image: dict[str, Any] | None = None
    mime_type: str | None = None
    data: str | None = None
    name: str | None = None
    arguments: dict[str, Any] | None = None
    output: dict[str, Any] | None = None


class ConversationItem(BaseModel):
    id: str
    role: str
    status: str = "completed"
    content: list[ContentPart] = Field(default_factory=list)


class ResponseRequest(BaseModel):
    modalities: list[str] = Field(default_factory=lambda: ["audio", "text"])
    instructions: str | None = None
    conversation: str = "default"


class EventEnvelope(BaseModel):
    type: str
    event_id: str | None = None
    timestamp_ms: int | None = None
    session_id: str | None = None
    response_id: str | None = None
    data: dict[str, Any] = Field(default_factory=dict)


@dataclass(slots=True)
class ImageFrame:
    mime_type: str
    data: bytes
    timestamp_ms: int


@dataclass(slots=True)
class AudioTurn:
    data: bytes
    sample_rate_hz: int
    timestamp_ms: int
    transcript: str = ""


@dataclass(slots=True)
class SessionState:
    id: str
    config: SessionConfig
    created_at_ms: int
    conversation: list[ConversationItem] = field(default_factory=list)
    audio_buffer: bytearray = field(default_factory=bytearray)
    recent_images: deque[ImageFrame] = field(default_factory=deque)
    recent_audio_turns: deque[AudioTurn] = field(default_factory=deque)
    active_response_id: str | None = None
    active_response_task: asyncio.Task[None] | None = None
    active_response_cancel: asyncio.Event | None = None
    active_response_cancel_reason: str | None = None
    speech_timer_task: asyncio.Task[None] | None = None
    speech_started: bool = False
    pending_tool_calls: dict[str, dict[str, Any]] = field(default_factory=dict)

    def latest_image(self) -> ImageFrame | None:
        if not self.recent_images:
            return None
        return self.recent_images[-1]

    def recent_image_list(self) -> list[ImageFrame]:
        return list(self.recent_images)
