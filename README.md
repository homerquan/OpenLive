# OpenLive

OpenLive is a Python reference implementation of the `SPEC.md` live multimodal API. It exposes a Gemini-Live-inspired WebSocket endpoint, keeps API and model-serving concerns separate, and ships with a mock backend so the full protocol can be exercised locally without downloading foundation models.

A separate Node.js sample UI lives in `openlive-sample-ui/` for quickly testing the live API with a mobile-first camera and microphone client.

OpenLive now supports two runtime modes:

- `standard`: the current modular stack, with separate STT, vision, reasoning, and TTS adapters
- `universal`: an experimental single-model path built around `Qwen/Qwen3-Omni-30B-A3B-Instruct`

Real speech-to-text is available through an optional `faster-whisper` adapter, and semantic frame captions are available through an optional `transformers` image-to-text adapter. The default reasoning and TTS layers remain lightweight reference implementations in `standard` mode.

Documentation lives in [`/docs`](docs/README.md):

- [Getting Started](docs/getting-started.md)
- [Architecture](docs/architecture.md)
- [Configuration](docs/configuration.md)
- [Protocol Guide](docs/protocol.md)
- [Operations](docs/operations.md)
