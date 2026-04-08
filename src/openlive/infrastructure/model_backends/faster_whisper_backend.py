from __future__ import annotations

import asyncio
import importlib
import tempfile
import wave
from pathlib import Path
from typing import Any

from openlive.application.contracts import SpeechToTextService
from openlive.infrastructure.config import Settings


class FasterWhisperSpeechToTextService(SpeechToTextService):
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._model = None

    def is_ready(self) -> bool:
        return self._model is not None

    async def transcribe(self, audio_bytes: bytes, sample_rate_hz: int) -> str:
        if not audio_bytes:
            return ""
        return await asyncio.to_thread(
            self._transcribe_sync,
            audio_bytes,
            sample_rate_hz,
        )

    def _transcribe_sync(self, audio_bytes: bytes, sample_rate_hz: int) -> str:
        model = self._get_model()
        wav_path = self._write_temp_wav(audio_bytes, sample_rate_hz)
        try:
            transcribe_kwargs: dict[str, Any] = {
                "beam_size": self._settings.faster_whisper_beam_size,
                "vad_filter": self._settings.faster_whisper_vad_filter,
            }
            if self._settings.faster_whisper_language:
                transcribe_kwargs["language"] = self._settings.faster_whisper_language

            segments, _info = model.transcribe(str(wav_path), **transcribe_kwargs)
            text = " ".join(segment.text.strip() for segment in segments).strip()
            return text
        finally:
            wav_path.unlink(missing_ok=True)

    def _get_model(self):
        if self._model is not None:
            return self._model

        try:
            faster_whisper = importlib.import_module("faster_whisper")
        except ImportError as exc:  # pragma: no cover - depends on optional install
            raise RuntimeError(
                "faster-whisper is not installed. Install with `pip install -e '.[stt]'`."
            ) from exc

        whisper_model = faster_whisper.WhisperModel
        self._model = whisper_model(
            self._settings.faster_whisper_model_size,
            device=self._settings.faster_whisper_device,
            compute_type=self._settings.faster_whisper_compute_type,
        )
        return self._model

    @staticmethod
    def _write_temp_wav(audio_bytes: bytes, sample_rate_hz: int) -> Path:
        with tempfile.NamedTemporaryFile(delete=False, suffix=".wav") as handle:
            temp_path = Path(handle.name)

        with wave.open(str(temp_path), "wb") as wav_file:
            wav_file.setnchannels(1)
            wav_file.setsampwidth(2)
            wav_file.setframerate(sample_rate_hz)
            wav_file.writeframes(audio_bytes)

        return temp_path
