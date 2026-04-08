from __future__ import annotations

import asyncio
import base64
import binascii
import logging
from collections import deque
from collections.abc import Awaitable, Callable
from contextlib import suppress
from typing import Any

from openlive.application.contracts import ModelBundle
from openlive.application.response_pipeline import EventEmitter, ResponsePipeline
from openlive.domain.errors import ProtocolError, ResponseCanceled, UnauthorizedError
from openlive.domain.models import AudioTurn, ContentPart, ConversationItem, EventEnvelope, ImageFrame, ResponseRequest, SessionConfig, SessionState
from openlive.infrastructure.config import Settings
from openlive.infrastructure.observability import OpenLiveMetrics
from openlive.infrastructure.runtime import merge_dicts, new_id, utc_timestamp_ms
from openlive.infrastructure.store.in_memory import InMemorySessionStore


class LiveSessionService:
    def __init__(
        self,
        settings: Settings,
        store: InMemorySessionStore,
        model_bundle: ModelBundle,
        response_pipeline: ResponsePipeline,
        metrics: OpenLiveMetrics,
        requested_model: str | None,
    ) -> None:
        self._settings = settings
        self._store = store
        self._model_bundle = model_bundle
        self._response_pipeline = response_pipeline
        self._metrics = metrics
        self._requested_model = requested_model
        self._session: SessionState | None = None
        self._logger = logging.getLogger(__name__)

    def authorize(self, authorization_header: str | None) -> None:
        if not self._settings.api_tokens:
            return
        if not authorization_header or not authorization_header.startswith("Bearer "):
            raise UnauthorizedError("Bearer token required.")
        token = authorization_header.removeprefix("Bearer ").strip()
        if token not in self._settings.api_tokens:
            raise UnauthorizedError("Invalid bearer token.")

    async def handle_event(self, payload: dict[str, Any], emitter: EventEmitter) -> None:
        event = EventEnvelope.model_validate(payload)
        self._metrics.websocket_events_total.labels("in", event.type).inc()

        handlers: dict[str, Callable[[EventEnvelope, EventEmitter], Awaitable[None]]] = {
            "session.setup": self._handle_session_setup,
            "session.update": self._handle_session_update,
            "input_audio_buffer.append": self._handle_audio_append,
            "input_audio_buffer.commit": self._handle_audio_commit,
            "input_audio_buffer.clear": self._handle_audio_clear,
            "input_image.append": self._handle_image_append,
            "conversation.item.create": self._handle_conversation_item_create,
            "response.create": self._handle_response_create,
            "response.cancel": self._handle_response_cancel,
            "tool.result": self._handle_tool_result,
        }
        handler = handlers.get(event.type)
        if not handler:
            raise ProtocolError("invalid_event", f"Unknown event type '{event.type}'.")
        await handler(event, emitter)

    async def close(self, emitter: EventEmitter | None = None) -> None:
        if not self._session:
            return
        await self._cancel_silence_timer(self._session)
        await self._cancel_active_response(self._session, "session_closed", None)
        session_id = self._session.id
        if emitter:
            with suppress(Exception):
                await emitter(
                    EventEnvelope(
                        type="session.closed",
                        session_id=session_id,
                        timestamp_ms=utc_timestamp_ms(),
                        data={"session": {"id": session_id}},
                    )
                )
        await self._store.delete(session_id)
        self._session = None

    async def _handle_session_setup(
        self, event: EventEnvelope, emitter: EventEmitter
    ) -> None:
        if self._session is not None:
            raise ProtocolError(
                "invalid_event",
                "session.setup can only be sent once per connection.",
            )

        incoming_session = event.data.get("session")
        if not isinstance(incoming_session, dict):
            raise ProtocolError("invalid_payload", "session.setup requires data.session.")

        default_config = {
            "model": self._requested_model or self._default_session_model(),
            "instructions": (
                "You are a live visual assistant for a demo. Answer customer "
                "questions about what you see in the incoming camera feed and any "
                "recent audio context. Be clear, concise, and grounded in the visible scene."
            ),
            "voice": {"name": "default"},
            "audio": {
                "input": {
                    "encoding": "pcm_s16le",
                    "sample_rate_hz": 16000,
                    "channels": 1,
                },
                "output": {
                    "encoding": "pcm_s16le",
                    "sample_rate_hz": 24000,
                    "channels": 1,
                },
            },
            "generation": {
                "modalities": ["audio", "text"],
                "temperature": 0.7,
                "max_output_tokens": 512,
            },
            "transcription": {"input_audio": True, "output_audio": True},
            "turn_detection": {
                "mode": "auto",
                "silence_duration_ms": 700,
                "prefix_padding_ms": 300,
            },
            "tools": [],
            "metadata": {},
        }
        merged = merge_dicts(default_config, incoming_session)
        config = SessionConfig.model_validate(merged)

        session = SessionState(
            id=new_id("sess"),
            config=config,
            created_at_ms=utc_timestamp_ms(),
            recent_images=deque(maxlen=self._settings.max_recent_images),
            recent_audio_turns=deque(maxlen=self._deque_maxlen(self._settings.context_max_audio_turns)),
        )
        self._session = session
        await self._store.save(session)

        await emitter(
            EventEnvelope(
                type="session.created",
                session_id=session.id,
                timestamp_ms=utc_timestamp_ms(),
                data={
                    "session": {
                        "id": session.id,
                        "model": session.config.model,
                        "turn_detection": session.config.turn_detection.model_dump(),
                    }
                },
            )
        )
        await emitter(
            EventEnvelope(
                type="rate_limits.updated",
                session_id=session.id,
                timestamp_ms=utc_timestamp_ms(),
                data={
                    "max_audio_buffer_ms": self._settings.rate_limit_max_audio_buffer_ms,
                    "recommended_image_fps": self._settings.rate_limit_recommended_image_fps,
                    "max_inflight_responses": self._settings.rate_limit_max_inflight_responses,
                },
            )
        )

    async def _handle_session_update(
        self, event: EventEnvelope, emitter: EventEmitter
    ) -> None:
        session = self._require_session()
        session_patch = event.data.get("session")
        if not isinstance(session_patch, dict):
            raise ProtocolError("invalid_payload", "session.update requires data.session.")

        merged = merge_dicts(session.config.model_dump(), session_patch)
        session.config = SessionConfig.model_validate(merged)
        await self._store.save(session)
        await emitter(
            EventEnvelope(
                type="session.updated",
                session_id=session.id,
                timestamp_ms=utc_timestamp_ms(),
                data={
                    "session": {
                        "id": session.id,
                        "model": session.config.model,
                        "turn_detection": session.config.turn_detection.model_dump(),
                    }
                },
            )
        )

    async def _handle_audio_append(
        self, event: EventEnvelope, emitter: EventEmitter
    ) -> None:
        session = self._require_session()
        audio_b64 = event.data.get("audio")
        if not isinstance(audio_b64, str):
            raise ProtocolError("invalid_payload", "input_audio_buffer.append requires data.audio.")
        audio_bytes = self._decode_base64(audio_b64, field_name="audio")
        if not audio_bytes:
            return

        if (
            session.active_response_id
            and session.config.turn_detection.mode == "auto"
        ):
            await self._cancel_active_response(session, "barge_in", emitter)

        if not session.speech_started:
            session.speech_started = True
            await emitter(
                EventEnvelope(
                    type="input_audio_buffer.speech_started",
                    session_id=session.id,
                    timestamp_ms=utc_timestamp_ms(),
                    data={"offset_ms": 0},
                )
            )

        session.audio_buffer.extend(audio_bytes)
        await self._store.save(session)
        await self._schedule_silence_timer(session, emitter)

    async def _handle_audio_commit(
        self, event: EventEnvelope, emitter: EventEmitter
    ) -> None:
        del event
        session = self._require_session()
        await self._cancel_silence_timer(session)
        await self._finalize_audio_buffer(session, emitter, auto_trigger=True)

    async def _handle_audio_clear(
        self, event: EventEnvelope, emitter: EventEmitter
    ) -> None:
        del event, emitter
        session = self._require_session()
        session.audio_buffer.clear()
        session.speech_started = False
        await self._cancel_silence_timer(session)
        await self._store.save(session)

    async def _handle_image_append(
        self, event: EventEnvelope, emitter: EventEmitter
    ) -> None:
        del emitter
        session = self._require_session()
        image = event.data.get("image")
        if not isinstance(image, dict):
            raise ProtocolError("invalid_payload", "input_image.append requires data.image.")
        image_payload = image.get("data")
        mime_type = image.get("mime_type", "image/jpeg")
        if not isinstance(image_payload, str):
            raise ProtocolError("invalid_payload", "input_image.append requires image.data.")
        image_bytes = self._decode_base64(image_payload, field_name="image.data")
        timestamp_ms = event.data.get("timestamp_ms", utc_timestamp_ms())
        session.recent_images.append(
            ImageFrame(mime_type=mime_type, data=image_bytes, timestamp_ms=timestamp_ms)
        )
        await self._store.save(session)

    async def _handle_conversation_item_create(
        self, event: EventEnvelope, emitter: EventEmitter
    ) -> None:
        session = self._require_session()
        item_data = event.data.get("item")
        if not isinstance(item_data, dict):
            raise ProtocolError(
                "invalid_payload",
                "conversation.item.create requires data.item.",
            )
        if "id" not in item_data:
            item_data["id"] = new_id("item")
        item = ConversationItem.model_validate(item_data)
        session.conversation.append(item)
        self._trim_conversation_window(session)
        await self._store.save(session)
        await emitter(
            EventEnvelope(
                type="conversation.item.created",
                session_id=session.id,
                timestamp_ms=utc_timestamp_ms(),
                data={"item": item.model_dump()},
            )
        )

    async def _handle_response_create(
        self, event: EventEnvelope, emitter: EventEmitter
    ) -> None:
        session = self._require_session()
        response_data = event.data.get("response", {})
        request = ResponseRequest.model_validate(response_data)
        await self._start_response(session, request, emitter)

    async def _handle_response_cancel(
        self, event: EventEnvelope, emitter: EventEmitter
    ) -> None:
        session = self._require_session()
        response_id = event.data.get("response_id")
        if response_id and response_id != session.active_response_id:
            raise ProtocolError("response_not_found", f"Response '{response_id}' is not active.")
        await self._cancel_active_response(session, "client_cancel", emitter)

    async def _handle_tool_result(
        self, event: EventEnvelope, emitter: EventEmitter
    ) -> None:
        del emitter
        session = self._require_session()
        tool_call_id = event.data.get("tool_call_id")
        output = event.data.get("output")
        if not isinstance(tool_call_id, str) or not isinstance(output, dict):
            raise ProtocolError("invalid_payload", "tool.result requires tool_call_id and output.")
        session.conversation.append(
            ConversationItem(
                id=new_id("item"),
                role="tool",
                content=[ContentPart(type="tool_result", output=output)],
            )
        )
        self._trim_conversation_window(session)
        await self._store.save(session)

    async def _schedule_silence_timer(
        self, session: SessionState, emitter: EventEmitter
    ) -> None:
        await self._cancel_silence_timer(session)

        async def _timer() -> None:
            await asyncio.sleep(session.config.turn_detection.silence_duration_ms / 1000)
            await self._finalize_audio_buffer(session, emitter, auto_trigger=True)

        session.speech_timer_task = asyncio.create_task(_timer())

    async def _cancel_silence_timer(self, session: SessionState) -> None:
        task = session.speech_timer_task
        if task:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
        session.speech_timer_task = None

    async def _finalize_audio_buffer(
        self,
        session: SessionState,
        emitter: EventEmitter,
        *,
        auto_trigger: bool,
    ) -> None:
        if not session.audio_buffer:
            session.speech_started = False
            return

        await emitter(
            EventEnvelope(
                type="input_audio_buffer.speech_stopped",
                session_id=session.id,
                timestamp_ms=utc_timestamp_ms(),
                data={"offset_ms": 0},
            )
        )

        audio_bytes = bytes(session.audio_buffer)
        session.audio_buffer.clear()
        session.speech_started = False

        transcript = await self._model_bundle.speech_to_text.transcribe(
            audio_bytes,
            session.config.audio["input"].sample_rate_hz,
        )
        session.recent_audio_turns.append(
            AudioTurn(
                data=audio_bytes,
                sample_rate_hz=session.config.audio["input"].sample_rate_hz,
                timestamp_ms=utc_timestamp_ms(),
                transcript=transcript,
            )
        )
        item = ConversationItem(
            id=new_id("item"),
            role="user",
            content=[
                ContentPart(
                    type="input_audio",
                    audio=base64.b64encode(audio_bytes).decode("utf-8"),
                ),
                ContentPart(type="input_text", text=transcript),
            ],
        )
        session.conversation.append(item)
        self._trim_conversation_window(session)
        await self._store.save(session)

        if session.config.transcription.input_audio:
            await emitter(
                EventEnvelope(
                    type="conversation.item.input_audio_transcription.completed",
                    session_id=session.id,
                    timestamp_ms=utc_timestamp_ms(),
                    data={"item_id": item.id, "transcript": transcript},
                )
            )

        if (
            auto_trigger
            and session.config.turn_detection.mode == "auto"
            and transcript
        ):
            await self._start_response(
                session,
                ResponseRequest(
                    modalities=session.config.generation.modalities,
                    instructions=None,
                    conversation="default",
                ),
                emitter,
            )

    async def _start_response(
        self,
        session: SessionState,
        request: ResponseRequest,
        emitter: EventEmitter,
    ) -> None:
        if session.active_response_id:
            await self._cancel_active_response(session, "replaced", emitter)

        response_id = new_id("resp")
        cancel_signal = asyncio.Event()
        session.active_response_id = response_id
        session.active_response_cancel = cancel_signal
        session.active_response_cancel_reason = None

        async def _runner() -> None:
            self._metrics.responses_total.labels("started").inc()
            try:
                await self._response_pipeline.stream_response(
                    session,
                    request,
                    response_id,
                    cancel_signal,
                    emitter,
                )
                self._metrics.responses_total.labels("completed").inc()
            except ResponseCanceled:
                self._metrics.responses_total.labels("canceled").inc()
            except Exception:  # pragma: no cover - defensive production path
                self._logger.exception("response pipeline failed")
                await emitter(
                    EventEnvelope(
                        type="error",
                        session_id=session.id,
                        response_id=response_id,
                        timestamp_ms=utc_timestamp_ms(),
                        data={
                            "code": "internal_error",
                            "message": "Response pipeline failed.",
                            "fatal": False,
                        },
                    )
                )
            finally:
                session.active_response_id = None
                session.active_response_cancel = None
                session.active_response_cancel_reason = None
                session.active_response_task = None
                await self._store.save(session)

        session.active_response_task = asyncio.create_task(_runner())
        await self._store.save(session)

    async def _cancel_active_response(
        self,
        session: SessionState,
        reason: str,
        emitter: EventEmitter | None,
    ) -> None:
        if not session.active_response_task or not session.active_response_cancel:
            return
        session.active_response_cancel_reason = reason
        if emitter is None:
            session.active_response_task.cancel()
            with suppress(asyncio.CancelledError):
                await session.active_response_task
            session.active_response_task = None
            session.active_response_cancel = None
            session.active_response_cancel_reason = None
            session.active_response_id = None
            await self._store.save(session)
            return
        session.active_response_cancel.set()
        with suppress(asyncio.CancelledError, ResponseCanceled):
            await session.active_response_task
        session.active_response_task = None
        session.active_response_cancel = None
        session.active_response_cancel_reason = None
        session.active_response_id = None
        await self._store.save(session)

    def _require_session(self) -> SessionState:
        if self._session is None:
            raise ProtocolError(
                "session_not_initialized",
                "session.setup must be the first message on the connection.",
            )
        return self._session

    def _trim_conversation_window(self, session: SessionState) -> None:
        limit = self._settings.context_max_conversation_items
        if limit > 0 and len(session.conversation) > limit:
            session.conversation[:] = session.conversation[-limit:]

    def _default_session_model(self) -> str:
        if self._settings.runtime_mode == "universal":
            return self._settings.qwen_omni_model_id
        return self._settings.default_model

    @staticmethod
    def _deque_maxlen(limit: int) -> int | None:
        if limit <= 0:
            return None
        return limit

    @staticmethod
    def _decode_base64(value: str, *, field_name: str) -> bytes:
        try:
            return base64.b64decode(value, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ProtocolError(
                "invalid_payload",
                f"Field '{field_name}' must be valid base64.",
            ) from exc
