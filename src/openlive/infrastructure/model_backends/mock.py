from __future__ import annotations

import asyncio
import math
import struct

from openlive.application.contracts import MultimodalContext, ReasoningService, SpeechToTextService, TextToSpeechService, VisionService
from openlive.infrastructure.runtime import chunk_text


class MockSpeechToTextService(SpeechToTextService):
    def is_ready(self) -> bool:
        return True

    async def transcribe(self, audio_bytes: bytes, sample_rate_hz: int) -> str:
        await asyncio.sleep(0.01)
        if not audio_bytes:
            return ""
        bytes_per_ms = (sample_rate_hz * 2) / 1000
        duration_ms = max(1, int(len(audio_bytes) / bytes_per_ms))
        return f"User audio captured for about {duration_ms} ms."


class MockVisionService(VisionService):
    def is_ready(self) -> bool:
        return True

    async def describe(self, image_bytes: bytes, mime_type: str) -> str:
        await asyncio.sleep(0.01)
        return f"Latest frame is a {mime_type} image with {len(image_bytes)} bytes."


class MockReasoningService(ReasoningService):
    def __init__(self, chunk_chars: int) -> None:
        self._chunk_chars = chunk_chars

    def is_ready(self) -> bool:
        return True

    async def stream_response(self, context: MultimodalContext) -> tuple[str, list[str]]:
        await asyncio.sleep(0.02)
        latest_user_text = ""
        for item in reversed(context.conversation):
            if item.role != "user":
                continue
            text_parts = [part.text for part in item.content if part.text]
            latest_user_text = " ".join(text_parts).strip()
            if latest_user_text:
                break

        parts: list[str] = []
        if latest_user_text:
            parts.append(f"You asked: {latest_user_text}")
        else:
            parts.append("I am ready for the next turn")

        if context.recent_image_contexts:
            visual_bits = [
                f"frame {index + 1}: {frame.summary}"
                for index, frame in enumerate(context.recent_image_contexts)
            ]
            if latest_user_text:
                parts.append(
                    "Based on the recent camera frames, here is the visible context: "
                    + "; ".join(visual_bits)
                )
            else:
                parts.append(
                    "Recent camera context in the current sliding window: "
                    + "; ".join(visual_bits)
                )

        parts.append(
            "This server is running in mock mode, so it confirms the session flow and payloads rather than performing full multimodal reasoning"
        )

        if context.response_instructions:
            parts.append(f"Response style requested: {context.response_instructions}")

        final_text = ". ".join(parts).strip() + "."
        return final_text, chunk_text(final_text, self._chunk_chars)


class MockTextToSpeechService(TextToSpeechService):
    def is_ready(self) -> bool:
        return True

    async def synthesize_stream(self, text: str, sample_rate_hz: int) -> list[bytes]:
        await asyncio.sleep(0.01)
        duration_seconds = min(max(len(text) * 0.015, 0.25), 2.0)
        sample_count = int(sample_rate_hz * duration_seconds)
        amplitude = 1800
        frequency = 440.0
        pcm = bytearray()
        for i in range(sample_count):
            sample = int(amplitude * math.sin(2 * math.pi * frequency * (i / sample_rate_hz)))
            pcm.extend(struct.pack("<h", sample))
        chunk_size = sample_rate_hz // 5 * 2
        return [bytes(pcm[index:index + chunk_size]) for index in range(0, len(pcm), chunk_size)]
