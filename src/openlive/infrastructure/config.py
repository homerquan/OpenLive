from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="OPENLIVE_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "openlive"
    environment: str = "development"
    log_level: str = "INFO"
    host: str = "0.0.0.0"
    port: int = 8000
    reload: bool = False
    runtime_mode: Literal["standard", "universal"] = "standard"
    backend_provider: str = "mock"
    stt_provider: str = "mock"
    vision_provider: str = "mock"
    default_model: str = "qwen2.5-omni"
    max_recent_images: int = 3
    context_max_conversation_items: int = 12
    context_max_image_frames: int = 3
    context_max_audio_turns: int = 3
    rate_limit_max_audio_buffer_ms: int = 4000
    rate_limit_recommended_image_fps: int = 1
    rate_limit_max_inflight_responses: int = 1
    response_chunk_chars: int = 24
    faster_whisper_model_size: str = "base"
    faster_whisper_device: str = "cpu"
    faster_whisper_compute_type: str = "int8"
    faster_whisper_beam_size: int = 5
    faster_whisper_language: str | None = "en"
    faster_whisper_vad_filter: bool = True
    image_to_text_model_id: str = "Salesforce/blip-image-captioning-base"
    image_to_text_device: str = "cpu"
    image_to_text_max_new_tokens: int = 32
    qwen_omni_model_id: str = "Qwen/Qwen3-Omni-30B-A3B-Instruct"
    qwen_omni_device_map: str = "auto"
    qwen_omni_dtype: str = "auto"
    qwen_omni_attn_implementation: str | None = None
    qwen_omni_speaker: str = "Ethan"
    qwen_omni_use_audio_in_video: bool = True
    api_tokens: list[str] = Field(default_factory=list)

    @field_validator("api_tokens", mode="before")
    @classmethod
    def parse_api_tokens(cls, value: object) -> list[str]:
        if value is None or value == "":
            return []
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        if isinstance(value, list):
            return [str(item).strip() for item in value if str(item).strip()]
        raise ValueError("OPENLIVE_API_TOKENS must be a comma-separated string or a list.")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
