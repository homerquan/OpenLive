from __future__ import annotations

import asyncio
import base64
import logging
from collections.abc import Awaitable, Callable

from openlive.application.contracts import ImageFrameContext, ModelBundle, MultimodalContext
from openlive.domain.errors import ResponseCanceled
from openlive.domain.models import ContentPart, ConversationItem, EventEnvelope, ResponseRequest, SessionState
from openlive.infrastructure.config import Settings
from openlive.infrastructure.runtime import new_id, utc_timestamp_ms

EventEmitter = Callable[[EventEnvelope], Awaitable[None]]


class ResponsePipeline:
    def __init__(self, settings: Settings, model_bundle: ModelBundle) -> None:
        self._settings = settings
        self._model_bundle = model_bundle
        self._logger = logging.getLogger(__name__)

    async def stream_response(
        self,
        session: SessionState,
        request: ResponseRequest,
        response_id: str,
        cancel_signal: asyncio.Event,
        emitter: EventEmitter,
    ) -> None:
        await emitter(
            EventEnvelope(
                type="response.created",
                session_id=session.id,
                response_id=response_id,
                timestamp_ms=utc_timestamp_ms(),
                data={
                    "response": {
                        "id": response_id,
                        "status": "in_progress",
                        "modalities": request.modalities,
                    }
                },
            )
        )

        recent_images = self._bounded_tail(
            session.recent_image_list(),
            self._settings.context_max_image_frames,
        )
        recent_audio_turns = self._bounded_tail(
            list(session.recent_audio_turns),
            self._settings.context_max_audio_turns,
        )
        recent_image_contexts: list[ImageFrameContext] = []
        if self._model_bundle.omni is None:
            for image in recent_images:
                summary = await self._model_bundle.vision.describe(
                    image.data,
                    image.mime_type,
                )
                recent_image_contexts.append(
                    ImageFrameContext(
                        timestamp_ms=image.timestamp_ms,
                        mime_type=image.mime_type,
                        summary=summary,
                    )
                )

        latest_image = recent_images[-1] if recent_images else None
        latest_image_summary = recent_image_contexts[-1].summary if recent_image_contexts else None
        bounded_conversation = session.conversation[-self._settings.context_max_conversation_items :]

        context = MultimodalContext(
            session_instructions=session.config.instructions,
            response_instructions=request.instructions,
            conversation=bounded_conversation,
            latest_image=latest_image,
            latest_image_summary=latest_image_summary,
            recent_image_contexts=recent_image_contexts,
            recent_images=recent_images,
            recent_audio_turns=recent_audio_turns,
        )

        audio_chunks: list[bytes] = []
        if self._model_bundle.omni is not None:
            omni_response = await self._model_bundle.omni.generate(
                context=context,
                modalities=request.modalities,
                sample_rate_hz=session.config.audio["output"].sample_rate_hz,
                max_output_tokens=session.config.generation.max_output_tokens,
                temperature=session.config.generation.temperature,
            )
            text = omni_response.text
            deltas = omni_response.text_deltas
            audio_chunks = omni_response.audio_chunks
        else:
            text, deltas = await self._model_bundle.reasoning.stream_response(context)
        try:
            for delta in deltas:
                if cancel_signal.is_set():
                    raise ResponseCanceled(
                        session.active_response_cancel_reason or "barge_in"
                    )
                if "text" in request.modalities:
                    await emitter(
                        EventEnvelope(
                            type="response.output_text.delta",
                            session_id=session.id,
                            response_id=response_id,
                            timestamp_ms=utc_timestamp_ms(),
                            data={"delta": delta},
                        )
                    )
                if (
                    "audio" in request.modalities
                    and session.config.transcription.output_audio
                ):
                    await emitter(
                        EventEnvelope(
                            type="response.output_audio_transcript.delta",
                            session_id=session.id,
                            response_id=response_id,
                            timestamp_ms=utc_timestamp_ms(),
                            data={"delta": delta},
                        )
                    )
                await asyncio.sleep(0.01)

            if "text" in request.modalities:
                await emitter(
                    EventEnvelope(
                        type="response.output_text.done",
                        session_id=session.id,
                        response_id=response_id,
                        timestamp_ms=utc_timestamp_ms(),
                        data={"text": text},
                    )
                )

            if "audio" in request.modalities:
                chunks = audio_chunks
                if self._model_bundle.omni is None:
                    chunks = await self._model_bundle.text_to_speech.synthesize_stream(
                        text,
                        session.config.audio["output"].sample_rate_hz,
                    )
                for chunk in chunks:
                    if cancel_signal.is_set():
                        raise ResponseCanceled(
                            session.active_response_cancel_reason or "barge_in"
                        )
                    await emitter(
                        EventEnvelope(
                            type="response.output_audio.delta",
                            session_id=session.id,
                            response_id=response_id,
                            timestamp_ms=utc_timestamp_ms(),
                            data={"audio": base64.b64encode(chunk).decode("utf-8")},
                        )
                    )
                    await asyncio.sleep(0.01)
                await emitter(
                    EventEnvelope(
                        type="response.output_audio.done",
                        session_id=session.id,
                        response_id=response_id,
                        timestamp_ms=utc_timestamp_ms(),
                        data={},
                    )
                )
                if session.config.transcription.output_audio:
                    await emitter(
                        EventEnvelope(
                            type="response.output_audio_transcript.done",
                            session_id=session.id,
                            response_id=response_id,
                            timestamp_ms=utc_timestamp_ms(),
                            data={"transcript": text},
                        )
                    )

            session.conversation.append(
                ConversationItem(
                    id=new_id("item"),
                    role="assistant",
                    content=[ContentPart(type="output_text", text=text)],
                )
            )
            if len(session.conversation) > self._settings.context_max_conversation_items:
                session.conversation[:] = session.conversation[-self._settings.context_max_conversation_items :]
            await emitter(
                EventEnvelope(
                    type="response.completed",
                    session_id=session.id,
                    response_id=response_id,
                    timestamp_ms=utc_timestamp_ms(),
                    data={"response": {"id": response_id, "status": "completed"}},
                )
            )
        except ResponseCanceled as exc:
            self._logger.info("response canceled", extra={"response_id": response_id, "reason": exc.reason})
            await emitter(
                EventEnvelope(
                    type="response.canceled",
                    session_id=session.id,
                    response_id=response_id,
                    timestamp_ms=utc_timestamp_ms(),
                    data={"reason": exc.reason},
                )
            )
            raise

    @staticmethod
    def _bounded_tail(items: list, limit: int) -> list:
        if limit <= 0:
            return []
        return items[-limit:]
