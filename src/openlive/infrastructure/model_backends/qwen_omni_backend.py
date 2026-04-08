from __future__ import annotations

import asyncio
import importlib
import struct
import tempfile
import wave
from pathlib import Path
from typing import Any

from openlive.application.contracts import MultimodalContext, OmniResponse, OmniService, SpeechToTextService
from openlive.infrastructure.config import Settings
from openlive.infrastructure.runtime import chunk_text


class QwenOmniUniversalRuntime:
    _AUDIO_OUTPUT_SYSTEM_PROMPT = (
        "You are Qwen, a virtual human developed by the Qwen Team, Alibaba Group, "
        "capable of perceiving auditory and visual inputs, as well as generating text and speech."
    )

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._processor = None
        self._thinker_model = None
        self._omni_model = None
        self._call_lock = asyncio.Lock()

    def is_ready(self) -> bool:
        return self._thinker_model is not None or self._omni_model is not None

    async def transcribe_audio(self, audio_bytes: bytes, sample_rate_hz: int) -> str:
        if not audio_bytes:
            return ""
        async with self._call_lock:
            return await asyncio.to_thread(
                self._transcribe_audio_sync,
                audio_bytes,
                sample_rate_hz,
            )

    async def generate(
        self,
        context: MultimodalContext,
        modalities: list[str],
        sample_rate_hz: int,
        max_output_tokens: int,
        temperature: float,
    ) -> OmniResponse:
        async with self._call_lock:
            return await asyncio.to_thread(
                self._generate_sync,
                context,
                modalities,
                sample_rate_hz,
                max_output_tokens,
                temperature,
            )

    async def warmup_text(self) -> None:
        async with self._call_lock:
            await asyncio.to_thread(self._get_thinker_runtime)

    def _transcribe_audio_sync(self, audio_bytes: bytes, sample_rate_hz: int) -> str:
        thinker, processor = self._get_thinker_runtime()
        with tempfile.TemporaryDirectory(prefix="openlive-qwen-omni-") as tmp_dir:
            tmp_path = Path(tmp_dir)
            audio_path = self._write_audio_file(tmp_path / "input.wav", audio_bytes, sample_rate_hz)
            conversation = [
                {
                    "role": "system",
                    "content": [{"type": "text", "text": "Transcribe the user's speech verbatim. Return plain text only."}],
                },
                {
                    "role": "user",
                    "content": [
                        {"type": "audio", "path": str(audio_path)},
                        {"type": "text", "text": "Transcribe this audio exactly."},
                    ],
                },
            ]
            return self._run_thinker_generation(
                thinker=thinker,
                processor=processor,
                conversation=conversation,
                max_output_tokens=64,
                temperature=0.0,
            )

    def _generate_sync(
        self,
        context: MultimodalContext,
        modalities: list[str],
        sample_rate_hz: int,
        max_output_tokens: int,
        temperature: float,
    ) -> OmniResponse:
        with tempfile.TemporaryDirectory(prefix="openlive-qwen-omni-") as tmp_dir:
            tmp_path = Path(tmp_dir)
            conversation = self._build_conversation(
                context=context,
                tmp_path=tmp_path,
                audio_output="audio" in modalities,
            )
            bounded_tokens = max(8, min(max_output_tokens, 64))
            if "audio" in modalities:
                model, processor = self._get_omni_runtime()
                text, audio = self._run_omni_generation(
                    omni=model,
                    processor=processor,
                    conversation=conversation,
                    max_output_tokens=bounded_tokens,
                    temperature=temperature,
                )
                return OmniResponse(
                    text=text,
                    text_deltas=chunk_text(text, self._settings.response_chunk_chars),
                    audio_chunks=self._audio_to_chunks(audio, sample_rate_hz),
                )

            thinker, processor = self._get_thinker_runtime()
            text = self._run_thinker_generation(
                thinker=thinker,
                processor=processor,
                conversation=conversation,
                max_output_tokens=bounded_tokens,
                temperature=temperature,
            )
            return OmniResponse(
                text=text,
                text_deltas=chunk_text(text, self._settings.response_chunk_chars),
            )

    def _build_conversation(
        self,
        *,
        context: MultimodalContext,
        tmp_path: Path,
        audio_output: bool,
    ) -> list[dict[str, Any]]:
        conversation: list[dict[str, Any]] = [
            {
                "role": "system",
                "content": [
                    {
                        "type": "text",
                        "text": self._AUDIO_OUTPUT_SYSTEM_PROMPT if audio_output else context.session_instructions,
                    }
                ],
            }
        ]

        user_content: list[dict[str, Any]] = []
        for index, image in enumerate(context.recent_images or [], start=1):
            suffix = self._image_suffix(image.mime_type)
            image_path = tmp_path / f"frame_{index}{suffix}"
            image_path.write_bytes(image.data)
            user_content.append({"type": "image", "path": str(image_path)})

        for index, audio_turn in enumerate(context.recent_audio_turns or [], start=1):
            audio_path = tmp_path / f"audio_turn_{index}.wav"
            self._write_audio_file(audio_path, audio_turn.data, audio_turn.sample_rate_hz)
            user_content.append({"type": "audio", "path": str(audio_path)})

        prompt_sections: list[str] = [
            "Continue the live multimodal conversation using the attached recent frames and audio turns.",
        ]
        transcript = self._render_conversation_text(context)
        if transcript:
            prompt_sections.append(f"Conversation so far:\n{transcript}")
        if context.response_instructions:
            prompt_sections.append(f"Response style:\n{context.response_instructions}")
        prompt_sections.append(
            "Answer the user's latest question directly and ground the answer in the attached media."
        )
        user_content.append({"type": "text", "text": "\n\n".join(prompt_sections)})
        conversation.append({"role": "user", "content": user_content})
        return conversation

    def _run_thinker_generation(
        self,
        *,
        thinker,
        processor,
        conversation: list[dict[str, Any]],
        max_output_tokens: int,
        temperature: float,
    ) -> str:
        inputs = processor.apply_chat_template(
            conversation,
            load_audio_from_video=self._settings.qwen_omni_use_audio_in_video,
            add_generation_prompt=True,
            tokenize=True,
            return_dict=True,
            return_tensors="pt",
            fps=1,
            padding=True,
            use_audio_in_video=self._settings.qwen_omni_use_audio_in_video,
        ).to(thinker.device)
        generate_kwargs: dict[str, Any] = {
            "use_audio_in_video": self._settings.qwen_omni_use_audio_in_video,
            "max_new_tokens": max_output_tokens,
        }
        if temperature > 0:
            generate_kwargs["do_sample"] = True
            generate_kwargs["temperature"] = temperature
        else:
            generate_kwargs["do_sample"] = False
        output_ids = thinker.generate(**inputs, **generate_kwargs)
        decoded = processor.batch_decode(
            output_ids,
            skip_special_tokens=True,
            clean_up_tokenization_spaces=False,
        )
        return self._decode_last_text(decoded)

    def _run_omni_generation(
        self,
        *,
        omni,
        processor,
        conversation: list[dict[str, Any]],
        max_output_tokens: int,
        temperature: float,
    ) -> tuple[str, Any]:
        inputs = processor.apply_chat_template(
            conversation,
            load_audio_from_video=self._settings.qwen_omni_use_audio_in_video,
            add_generation_prompt=True,
            tokenize=True,
            return_dict=True,
            return_tensors="pt",
            fps=1,
            padding=True,
            use_audio_in_video=self._settings.qwen_omni_use_audio_in_video,
        ).to(omni.device)
        generate_kwargs: dict[str, Any] = {
            "use_audio_in_video": self._settings.qwen_omni_use_audio_in_video,
            "max_new_tokens": max_output_tokens,
            "thinker_max_new_tokens": max_output_tokens,
            "speaker": self._settings.qwen_omni_speaker,
        }
        if temperature > 0:
            generate_kwargs["thinker_do_sample"] = True
            generate_kwargs["talker_do_sample"] = True
            generate_kwargs["temperature"] = temperature
        else:
            generate_kwargs["thinker_do_sample"] = False
            generate_kwargs["talker_do_sample"] = False

        try:
            output_ids, audio = omni.generate(**inputs, **generate_kwargs)
        except TypeError as exc:
            if "speaker" in str(exc):
                generate_kwargs.pop("speaker", None)
                generate_kwargs["spk"] = self._settings.qwen_omni_speaker
                output_ids, audio = omni.generate(**inputs, **generate_kwargs)
            else:
                raise

        decoded = processor.batch_decode(
            output_ids,
            skip_special_tokens=True,
            clean_up_tokenization_spaces=False,
        )
        return self._decode_last_text(decoded), audio

    def _get_processor(self):
        if self._processor is not None:
            return self._processor
        try:
            transformers = importlib.import_module("transformers")
        except ImportError as exc:  # pragma: no cover
            raise RuntimeError(
                "Universal mode requires transformers with Qwen3-Omni support."
            ) from exc
        processor_cls = getattr(transformers, "Qwen3OmniMoeProcessor", None)
        if processor_cls is None:
            raise RuntimeError("Qwen3-Omni processor is not available in the installed transformers build.")
        self._processor = processor_cls.from_pretrained(self._settings.qwen_omni_model_id)
        return self._processor

    def _get_thinker_runtime(self):
        if self._thinker_model is not None:
            return self._thinker_model, self._get_processor()
        try:
            transformers = importlib.import_module("transformers")
        except ImportError as exc:  # pragma: no cover
            raise RuntimeError(
                "Universal mode requires transformers with Qwen3-Omni support."
            ) from exc
        thinker_cls = getattr(transformers, "Qwen3OmniMoeThinkerForConditionalGeneration", None)
        if thinker_cls is None:
            raise RuntimeError("Qwen3-Omni thinker model is not available in the installed transformers build.")
        self._thinker_model = thinker_cls.from_pretrained(
            self._settings.qwen_omni_model_id,
            dtype=self._settings.qwen_omni_dtype,
            device_map=self._normalize_device_map(self._settings.qwen_omni_device_map),
        )
        return self._thinker_model, self._get_processor()

    def _get_omni_runtime(self):
        if self._omni_model is not None:
            return self._omni_model, self._get_processor()
        try:
            transformers = importlib.import_module("transformers")
        except ImportError as exc:  # pragma: no cover
            raise RuntimeError(
                "Universal mode requires transformers with Qwen3-Omni support."
            ) from exc
        omni_cls = getattr(transformers, "Qwen3OmniMoeForConditionalGeneration", None)
        if omni_cls is None:
            raise RuntimeError("Qwen3-Omni omni model is not available in the installed transformers build.")
        model_kwargs: dict[str, Any] = {
            "dtype": self._settings.qwen_omni_dtype,
            "device_map": self._normalize_device_map(self._settings.qwen_omni_device_map),
            "enable_audio_output": True,
        }
        if self._settings.qwen_omni_attn_implementation:
            model_kwargs["attn_implementation"] = self._settings.qwen_omni_attn_implementation
        self._omni_model = omni_cls.from_pretrained(
            self._settings.qwen_omni_model_id,
            **model_kwargs,
        )
        return self._omni_model, self._get_processor()

    @staticmethod
    def _decode_last_text(decoded: list[str]) -> str:
        if not decoded:
            return ""
        return decoded[-1].strip()

    @staticmethod
    def _normalize_device_map(value: str):
        lowered = value.strip().lower()
        if lowered in {"auto", "balanced", "balanced_low_0", "sequential"}:
            return lowered
        if lowered in {"cuda", "cuda:0"}:
            return {"": 0}
        if lowered.isdigit():
            return {"": int(lowered)}
        return value

    @staticmethod
    def _render_conversation_text(context: MultimodalContext) -> str:
        lines: list[str] = []
        for item in context.conversation:
            text_parts = [part.text.strip() for part in item.content if part.text and part.text.strip()]
            if text_parts:
                lines.append(f"{item.role}: {' '.join(text_parts)}")
        return "\n".join(lines)

    @staticmethod
    def _write_audio_file(path: Path, audio_bytes: bytes, sample_rate_hz: int) -> Path:
        with wave.open(str(path), "wb") as wav_file:
            wav_file.setnchannels(1)
            wav_file.setsampwidth(2)
            wav_file.setframerate(sample_rate_hz)
            wav_file.writeframes(audio_bytes)
        return path

    @staticmethod
    def _image_suffix(mime_type: str) -> str:
        mapping = {
            "image/jpeg": ".jpg",
            "image/png": ".png",
            "image/webp": ".webp",
        }
        return mapping.get(mime_type, ".img")

    @staticmethod
    def _audio_to_chunks(audio, sample_rate_hz: int) -> list[bytes]:
        if audio is None:
            return []
        tensor = audio
        if hasattr(tensor, "detach"):
            tensor = tensor.detach()
        if hasattr(tensor, "cpu"):
            tensor = tensor.cpu()
        if hasattr(tensor, "reshape"):
            tensor = tensor.reshape(-1)
        if hasattr(tensor, "tolist"):
            samples = tensor.tolist()
        else:
            samples = list(tensor)

        pcm = bytearray()
        for sample in samples:
            clipped = max(-1.0, min(1.0, float(sample)))
            pcm.extend(struct.pack("<h", int(clipped * 32767)))

        chunk_size = max(2, sample_rate_hz // 5 * 2)
        return [bytes(pcm[index:index + chunk_size]) for index in range(0, len(pcm), chunk_size)]


class QwenOmniSpeechToTextService(SpeechToTextService):
    def __init__(self, runtime: QwenOmniUniversalRuntime) -> None:
        self._runtime = runtime

    def is_ready(self) -> bool:
        return self._runtime.is_ready()

    async def transcribe(self, audio_bytes: bytes, sample_rate_hz: int) -> str:
        return await self._runtime.transcribe_audio(audio_bytes, sample_rate_hz)


class QwenOmniService(OmniService):
    def __init__(self, runtime: QwenOmniUniversalRuntime) -> None:
        self._runtime = runtime

    def is_ready(self) -> bool:
        return self._runtime.is_ready()

    async def warmup_text(self) -> None:
        await self._runtime.warmup_text()

    async def generate(
        self,
        context: MultimodalContext,
        modalities: list[str],
        sample_rate_hz: int,
        max_output_tokens: int,
        temperature: float,
    ) -> OmniResponse:
        return await self._runtime.generate(
            context,
            modalities,
            sample_rate_hz,
            max_output_tokens,
            temperature,
        )
