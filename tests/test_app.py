from __future__ import annotations

import asyncio
import base64
import os
import sys
import types

from fastapi.testclient import TestClient

from openlive.api.app import create_app
from openlive.infrastructure.config import Settings, get_settings
from openlive.infrastructure.model_backends.factory import build_speech_to_text_service
from openlive.infrastructure.model_backends.faster_whisper_backend import FasterWhisperSpeechToTextService
from openlive.infrastructure.model_backends.factory import build_vision_service
from openlive.infrastructure.model_backends.factory import build_model_bundle
from openlive.infrastructure.model_backends.qwen_omni_backend import QwenOmniUniversalRuntime
from openlive.infrastructure.model_backends.transformers_vision_backend import TransformersImageToTextVisionService
from openlive.main import run


def build_client() -> TestClient:
    return TestClient(create_app())


def collect_until(websocket, event_type: str) -> list[dict]:
    events: list[dict] = []
    while True:
        event = websocket.receive_json()
        events.append(event)
        if event["type"] == event_type:
            return events


def test_health_and_metrics_endpoints() -> None:
    with build_client() as client:
        health = client.get("/healthz")
        ready = client.get("/readyz")
        metrics = client.get("/metrics")

    assert health.status_code == 200
    assert health.json() == {"status": "ok", "model_ready": True}
    assert ready.status_code == 200
    assert ready.json() == {"status": "ready", "model_ready": True}
    assert metrics.status_code == 200
    assert "openlive_http_requests_total" in metrics.text


def test_health_reports_model_not_ready_before_lazy_models_load() -> None:
    settings = Settings(
        runtime_mode="standard",
        stt_provider="faster_whisper",
        vision_provider="transformers_image_to_text",
    )
    with TestClient(create_app(settings)) as client:
        health = client.get("/healthz")

    assert health.status_code == 200
    assert health.json() == {"status": "ok", "model_ready": False}


def test_manual_response_flow_streams_text_and_audio() -> None:
    with build_client() as client:
        with client.websocket_connect("/v1beta/live?model=qwen2.5-omni") as websocket:
            websocket.send_json(
                {
                    "type": "session.setup",
                    "data": {
                        "session": {
                            "turn_detection": {"mode": "manual"},
                            "generation": {"modalities": ["audio", "text"]},
                        }
                    },
                }
            )
            assert websocket.receive_json()["type"] == "session.created"
            assert websocket.receive_json()["type"] == "rate_limits.updated"

            websocket.send_json(
                {
                    "type": "conversation.item.create",
                    "data": {
                        "item": {
                            "role": "user",
                            "content": [{"type": "input_text", "text": "Describe the scene."}],
                        }
                    },
                }
            )
            created = websocket.receive_json()
            assert created["type"] == "conversation.item.created"

            websocket.send_json(
                {
                    "type": "response.create",
                    "data": {
                        "response": {
                            "modalities": ["audio", "text"],
                            "instructions": "Answer briefly.",
                        }
                    },
                }
            )
            events = collect_until(websocket, "response.completed")

    event_types = [event["type"] for event in events]
    assert "response.created" in event_types
    assert "response.output_text.delta" in event_types
    assert "response.output_text.done" in event_types
    assert "response.output_audio.delta" in event_types
    assert "response.output_audio.done" in event_types
    assert "response.output_audio_transcript.done" in event_types
    assert event_types[-1] == "response.completed"

    text_done_index = event_types.index("response.output_text.done")
    first_audio_index = event_types.index("response.output_audio.delta")
    assert text_done_index < first_audio_index

    final_text = next(
        event["data"]["text"]
        for event in events
        if event["type"] == "response.output_text.done"
    )
    assert "You asked: Describe the scene." in final_text
    assert "mock mode" in final_text


def test_audio_commit_transcribes_and_auto_responds() -> None:
    audio_chunk = base64.b64encode(b"\x01\x02" * 320).decode("utf-8")

    with build_client() as client:
        with client.websocket_connect("/v1beta/live") as websocket:
            websocket.send_json({"type": "session.setup", "data": {"session": {}}})
            assert websocket.receive_json()["type"] == "session.created"
            assert websocket.receive_json()["type"] == "rate_limits.updated"

            websocket.send_json(
                {"type": "input_audio_buffer.append", "data": {"audio": audio_chunk}}
            )
            speech_started = websocket.receive_json()
            assert speech_started["type"] == "input_audio_buffer.speech_started"

            websocket.send_json({"type": "input_audio_buffer.commit", "data": {}})
            events = collect_until(websocket, "response.completed")

    event_types = [event["type"] for event in events]
    assert "input_audio_buffer.speech_stopped" in event_types
    assert "conversation.item.input_audio_transcription.completed" in event_types
    assert "response.created" in event_types
    assert "response.completed" in event_types


def test_text_only_response_avoids_audio_events_and_mentions_visible_context() -> None:
    image_chunk = base64.b64encode(b"fake-jpeg-bytes").decode("utf-8")

    with build_client() as client:
        with client.websocket_connect("/v1beta/live") as websocket:
            websocket.send_json(
                {
                    "type": "session.setup",
                    "data": {
                        "session": {
                            "turn_detection": {"mode": "manual"},
                            "generation": {"modalities": ["text"]},
                        }
                    },
                }
            )
            assert websocket.receive_json()["type"] == "session.created"
            assert websocket.receive_json()["type"] == "rate_limits.updated"

            websocket.send_json(
                {
                    "type": "input_image.append",
                    "data": {
                        "image": {
                            "mime_type": "image/jpeg",
                            "data": image_chunk,
                        }
                    },
                }
            )

            websocket.send_json(
                {
                    "type": "conversation.item.create",
                    "data": {
                        "item": {
                            "role": "user",
                            "content": [{"type": "input_text", "text": "What can you tell me?"}],
                        }
                    },
                }
            )
            assert websocket.receive_json()["type"] == "conversation.item.created"

            websocket.send_json(
                {
                    "type": "response.create",
                    "data": {
                        "response": {
                            "modalities": ["text"],
                            "instructions": "Answer briefly.",
                        }
                    },
                }
            )
            events = collect_until(websocket, "response.completed")

    event_types = [event["type"] for event in events]
    assert "response.output_audio.delta" not in event_types
    assert "response.output_audio.done" not in event_types
    final_text = next(
        event["data"]["text"]
        for event in events
        if event["type"] == "response.output_text.done"
    )
    assert "What can you tell me?" in final_text
    assert "Based on the recent camera frames, here is the visible context" in final_text


def test_manual_mode_audio_append_does_not_barge_in_active_response() -> None:
    audio_chunk = base64.b64encode(b"\x01\x02" * 320).decode("utf-8")

    with build_client() as client:
        with client.websocket_connect("/v1beta/live") as websocket:
            websocket.send_json(
                {
                    "type": "session.setup",
                    "data": {
                        "session": {
                            "turn_detection": {"mode": "manual"},
                            "generation": {"modalities": ["text"]},
                        }
                    },
                }
            )
            assert websocket.receive_json()["type"] == "session.created"
            assert websocket.receive_json()["type"] == "rate_limits.updated"

            websocket.send_json(
                {
                    "type": "conversation.item.create",
                    "data": {
                        "item": {
                            "role": "user",
                            "content": [{"type": "input_text", "text": "Say hello"}],
                        }
                    },
                }
            )
            assert websocket.receive_json()["type"] == "conversation.item.created"

            websocket.send_json(
                {
                    "type": "response.create",
                    "data": {
                        "response": {
                            "modalities": ["text"],
                            "instructions": "Answer briefly.",
                        }
                    },
                }
            )

            websocket.send_json(
                {"type": "input_audio_buffer.append", "data": {"audio": audio_chunk}}
            )
            events = collect_until(websocket, "response.completed")

    event_types = [event["type"] for event in events]
    assert "response.canceled" not in event_types
    assert "response.completed" in event_types


def test_video_context_uses_multiple_recent_frames() -> None:
    image_one = base64.b64encode(b"frame-one").decode("utf-8")
    image_two = base64.b64encode(b"frame-two-is-newer").decode("utf-8")

    with build_client() as client:
        with client.websocket_connect("/v1beta/live") as websocket:
            websocket.send_json(
                {
                    "type": "session.setup",
                    "data": {
                        "session": {
                            "turn_detection": {"mode": "manual"},
                            "generation": {"modalities": ["text"]},
                        }
                    },
                }
            )
            assert websocket.receive_json()["type"] == "session.created"
            assert websocket.receive_json()["type"] == "rate_limits.updated"

            websocket.send_json(
                {
                    "type": "input_image.append",
                    "data": {"image": {"mime_type": "image/jpeg", "data": image_one}},
                }
            )
            websocket.send_json(
                {
                    "type": "input_image.append",
                    "data": {"image": {"mime_type": "image/jpeg", "data": image_two}},
                }
            )
            websocket.send_json(
                {
                    "type": "conversation.item.create",
                    "data": {
                        "item": {
                            "role": "user",
                            "content": [{"type": "input_text", "text": "Summarize the scene"}],
                        }
                    },
                }
            )
            assert websocket.receive_json()["type"] == "conversation.item.created"
            websocket.send_json(
                {
                    "type": "response.create",
                    "data": {"response": {"modalities": ["text"]}},
                }
            )
            events = collect_until(websocket, "response.completed")

    final_text = next(
        event["data"]["text"]
        for event in events
        if event["type"] == "response.output_text.done"
    )
    assert "frame 1:" in final_text
    assert "frame 2:" in final_text
    assert "9 bytes" in final_text
    assert "18 bytes" in final_text


def test_faster_whisper_service_uses_real_transcription_api(monkeypatch, tmp_path) -> None:
    captured: dict[str, object] = {}

    class FakeSegment:
        def __init__(self, text: str) -> None:
            self.text = text

    class FakeModel:
        def __init__(self, model_size: str, device: str, compute_type: str) -> None:
            captured["init"] = {
                "model_size": model_size,
                "device": device,
                "compute_type": compute_type,
            }

        def transcribe(self, audio_path: str, **kwargs):
            captured["audio_path"] = audio_path
            captured["kwargs"] = kwargs
            return iter([FakeSegment("hello"), FakeSegment("world")]), object()

    fake_module = types.SimpleNamespace(WhisperModel=FakeModel)
    monkeypatch.setitem(sys.modules, "faster_whisper", fake_module)

    settings = Settings(
        stt_provider="faster_whisper",
        faster_whisper_model_size="tiny",
        faster_whisper_device="cpu",
        faster_whisper_compute_type="int8",
        faster_whisper_beam_size=3,
        faster_whisper_language="en",
        faster_whisper_vad_filter=True,
    )
    service = FasterWhisperSpeechToTextService(settings)

    transcript = asyncio.run(service.transcribe(b"\x01\x02" * 1600, 16000))

    assert transcript == "hello world"
    assert captured["init"] == {
        "model_size": "tiny",
        "device": "cpu",
        "compute_type": "int8",
    }
    assert captured["kwargs"] == {
        "beam_size": 3,
        "vad_filter": True,
        "language": "en",
    }
    assert str(captured["audio_path"]).endswith(".wav")


def test_factory_builds_faster_whisper_stt_service() -> None:
    settings = Settings(stt_provider="faster_whisper")
    service = build_speech_to_text_service(settings)
    assert isinstance(service, FasterWhisperSpeechToTextService)


def test_factory_builds_transformers_vision_service() -> None:
    settings = Settings(vision_provider="transformers_image_to_text")
    service = build_vision_service(settings)
    assert isinstance(service, TransformersImageToTextVisionService)


def test_factory_builds_qwen_omni_bundle_in_universal_mode() -> None:
    settings = Settings(runtime_mode="universal")
    bundle = build_model_bundle(settings)
    assert bundle.omni is not None


def test_transformers_vision_service_uses_pipeline(monkeypatch) -> None:
    captured: dict[str, object] = {}

    class FakeImage:
        def convert(self, mode: str):
            captured["convert_mode"] = mode
            return self

    class FakeImageModule:
        @staticmethod
        def open(_source):
            captured["image_opened"] = True
            return FakeImage()

    def fake_pipeline(task: str, model: str, device: int):
        captured["pipeline_init"] = {
            "task": task,
            "model": model,
            "device": device,
        }

        def _runner(image, max_new_tokens: int):
            captured["runner"] = {
                "image_type": type(image).__name__,
                "max_new_tokens": max_new_tokens,
            }
            return [{"generated_text": "a red cup on a table"}]

        return _runner

    monkeypatch.setitem(sys.modules, "PIL.Image", FakeImageModule)
    monkeypatch.setitem(sys.modules, "transformers", types.SimpleNamespace(pipeline=fake_pipeline))

    settings = Settings(
        vision_provider="transformers_image_to_text",
        image_to_text_model_id="Salesforce/blip-image-captioning-base",
        image_to_text_device="cpu",
        image_to_text_max_new_tokens=16,
    )
    service = TransformersImageToTextVisionService(settings)

    caption = asyncio.run(service.describe(b"fake-image-bytes", "image/jpeg"))

    assert caption == "a red cup on a table"
    assert captured["pipeline_init"] == {
        "task": "image-to-text",
        "model": "Salesforce/blip-image-captioning-base",
        "device": -1,
    }
    assert captured["runner"] == {
        "image_type": "FakeImage",
        "max_new_tokens": 16,
    }


def test_qwen_omni_runtime_uses_thinker_for_text_and_omni_for_audio(monkeypatch) -> None:
    captured: dict[str, object] = {}

    class FakeInputs(dict):
        def __init__(self, target: str) -> None:
            super().__init__({"input_ids": [1, 2, 3], "target": target})
            self.to_calls: list[object] = []

        def to(self, target):
            self.to_calls.append(target)
            return self

    class FakeAudioTensor:
        def __init__(self, samples) -> None:
            self._samples = samples

        def detach(self):
            return self

        def cpu(self):
            return self

        def reshape(self, _size):
            return self

        def tolist(self):
            return self._samples

    class FakeThinkerModel:
        device = "cuda:0"

        @classmethod
        def from_pretrained(cls, model_id: str, **kwargs):
            captured["thinker_init"] = {"model_id": model_id, "kwargs": kwargs}
            return cls()

        def generate(self, **kwargs):
            captured.setdefault("thinker_generate_calls", []).append(kwargs)
            if kwargs.get("target") == "transcribe":
                return ["decoded-transcribe"]
            return ["decoded-thinker"]

    class FakeOmniModel:
        device = "cuda:1"

        @classmethod
        def from_pretrained(cls, model_id: str, **kwargs):
            captured["omni_init"] = {"model_id": model_id, "kwargs": kwargs}
            return cls()

        def generate(self, **kwargs):
            captured.setdefault("omni_generate_calls", []).append(kwargs)
            return ["decoded-omni"], FakeAudioTensor([0.0, 0.5, -0.5])

    class FakeProcessor:
        @classmethod
        def from_pretrained(cls, model_id: str):
            captured["processor_model_id"] = model_id
            return cls()

        def apply_chat_template(self, conversation, **kwargs):
            captured.setdefault("conversations", []).append(conversation)
            captured.setdefault("chat_template_calls", []).append(kwargs)
            user_text = conversation[-1]["content"][-1]["text"]
            target = "transcribe" if "Transcribe this audio exactly." in user_text else (
                "omni" if conversation[0]["content"][0]["text"].startswith("You are Qwen") else "thinker"
            )
            return FakeInputs(target)

        def batch_decode(self, _sequences, **kwargs):
            captured.setdefault("decode_calls", []).append(kwargs)
            if _sequences == ["decoded-transcribe"]:
                return ["verbatim transcript"]
            return ["I can see a phone UI on screen."]

    monkeypatch.setitem(
        sys.modules,
        "transformers",
        types.SimpleNamespace(
            Qwen3OmniMoeForConditionalGeneration=FakeOmniModel,
            Qwen3OmniMoeThinkerForConditionalGeneration=FakeThinkerModel,
            Qwen3OmniMoeProcessor=FakeProcessor,
        ),
    )

    settings = Settings(
        runtime_mode="universal",
        qwen_omni_model_id="Qwen/Qwen3-Omni-30B-A3B-Instruct",
        qwen_omni_attn_implementation="flash_attention_2",
        response_chunk_chars=12,
    )
    runtime = QwenOmniUniversalRuntime(settings)

    transcript = asyncio.run(runtime.transcribe_audio(b"\x01\x02" * 320, 16000))
    context = types.SimpleNamespace(
        session_instructions="You are a demo assistant.",
        response_instructions="Answer briefly.",
        conversation=[],
        latest_image=None,
        latest_image_summary=None,
        recent_image_contexts=[],
        recent_images=[
            types.SimpleNamespace(mime_type="image/png", data=b"png-bytes", timestamp_ms=1)
        ],
        recent_audio_turns=[
            types.SimpleNamespace(
                data=b"\x01\x02" * 160,
                sample_rate_hz=16000,
                timestamp_ms=2,
                transcript="hello there",
            )
        ],
    )
    text_response = asyncio.run(runtime.generate(context, ["text"], 24000, 48, 0.0))
    omni_response = asyncio.run(runtime.generate(context, ["text", "audio"], 24000, 128, 0.2))

    assert transcript == "verbatim transcript"
    assert text_response.text == "I can see a phone UI on screen."
    assert omni_response.text == "I can see a phone UI on screen."
    assert omni_response.audio_chunks
    assert captured["thinker_init"] == {
        "model_id": "Qwen/Qwen3-Omni-30B-A3B-Instruct",
        "kwargs": {
            "dtype": "auto",
            "device_map": "auto",
        },
    }
    assert captured["omni_init"] == {
        "model_id": "Qwen/Qwen3-Omni-30B-A3B-Instruct",
        "kwargs": {
            "dtype": "auto",
            "device_map": "auto",
            "enable_audio_output": True,
            "attn_implementation": "flash_attention_2",
        },
    }
    thinker_calls = captured["thinker_generate_calls"]
    assert thinker_calls[0]["max_new_tokens"] == 64
    assert thinker_calls[0]["do_sample"] is False
    assert thinker_calls[1]["max_new_tokens"] == 48
    assert thinker_calls[1]["do_sample"] is False
    omni_calls = captured["omni_generate_calls"]
    assert omni_calls[0]["speaker"] == "Ethan"
    assert omni_calls[0]["max_new_tokens"] == 64
    assert omni_calls[0]["thinker_max_new_tokens"] == 64
    assert omni_calls[0]["temperature"] == 0.2
    assert omni_calls[0]["thinker_do_sample"] is True
    assert omni_calls[0]["talker_do_sample"] is True


def test_run_cli_sets_runtime_mode_and_uses_uvicorn_factory(monkeypatch) -> None:
    recorded: dict[str, object] = {}

    def fake_run(*args, **kwargs):
        recorded["args"] = args
        recorded["kwargs"] = kwargs

    monkeypatch.setattr("openlive.main.uvicorn.run", fake_run)
    monkeypatch.delenv("OPENLIVE_RUNTIME_MODE", raising=False)

    run(["--mode", "universal"])

    assert os.environ["OPENLIVE_RUNTIME_MODE"] == "universal"
    assert recorded["args"] == ("openlive.main:create_app",)
    assert recorded["kwargs"]["factory"] is True
    os.environ.pop("OPENLIVE_RUNTIME_MODE", None)
    get_settings.cache_clear()


def test_sliding_conversation_window_keeps_recent_turns_only() -> None:
    with build_client() as client:
        with client.websocket_connect("/v1beta/live") as websocket:
            websocket.send_json(
                {
                    "type": "session.setup",
                    "data": {
                        "session": {
                            "turn_detection": {"mode": "manual"},
                            "generation": {"modalities": ["text"]},
                        }
                    },
                }
            )
            assert websocket.receive_json()["type"] == "session.created"
            assert websocket.receive_json()["type"] == "rate_limits.updated"

            for index in range(14):
                websocket.send_json(
                    {
                        "type": "conversation.item.create",
                        "data": {
                            "item": {
                                "role": "user",
                                "content": [
                                    {"type": "input_text", "text": f"message {index}"}
                                ],
                            }
                        },
                    }
                )
                assert websocket.receive_json()["type"] == "conversation.item.created"

            websocket.send_json(
                {
                    "type": "response.create",
                    "data": {"response": {"modalities": ["text"]}},
                }
            )
            events = collect_until(websocket, "response.completed")

    final_text = next(
        event["data"]["text"]
        for event in events
        if event["type"] == "response.output_text.done"
    )
    assert "message 13" in final_text
    assert "message 0" not in final_text


def test_invalid_event_returns_protocol_error() -> None:
    with build_client() as client:
        with client.websocket_connect("/v1beta/live") as websocket:
            websocket.send_json({"type": "session.setup", "data": {"session": {}}})
            websocket.receive_json()
            websocket.receive_json()

            websocket.send_json({"type": "unknown.event", "data": {}})
            error = websocket.receive_json()

    assert error["type"] == "error"
    assert error["data"]["code"] == "invalid_event"
