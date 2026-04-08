# Configuration

OpenLive loads configuration from environment variables using `pydantic-settings`.

## Core variables

| Variable | Default | Purpose |
| --- | --- | --- |
| `OPENLIVE_ENVIRONMENT` | `development` | Deployment environment label for logs and runtime behavior |
| `OPENLIVE_LOG_LEVEL` | `INFO` | Root log level |
| `OPENLIVE_HOST` | `0.0.0.0` | Bind address |
| `OPENLIVE_PORT` | `8000` | HTTP and WebSocket port |
| `OPENLIVE_RELOAD` | `false` | Enable local auto-reload |
| `OPENLIVE_RUNTIME_MODE` | `standard` | Runtime mode: `standard` or `universal` |
| `OPENLIVE_BACKEND_PROVIDER` | `mock` | Backend provider selector |
| `OPENLIVE_STT_PROVIDER` | `mock` | Speech-to-text provider: `mock` or `faster_whisper` |
| `OPENLIVE_VISION_PROVIDER` | `mock` | Vision provider: `mock` or `transformers_image_to_text` |
| `OPENLIVE_DEFAULT_MODEL` | `qwen2.5-omni` | Default model id when the query string omits `model` |
| `OPENLIVE_MAX_RECENT_IMAGES` | `3` | Number of live image frames retained in memory |
| `OPENLIVE_CONTEXT_MAX_CONVERSATION_ITEMS` | `12` | Sliding window size for recent conversation items |
| `OPENLIVE_CONTEXT_MAX_IMAGE_FRAMES` | `3` | Sliding window size for recent image frames |
| `OPENLIVE_CONTEXT_MAX_AUDIO_TURNS` | `3` | Sliding window size for recent raw audio turns |
| `OPENLIVE_RATE_LIMIT_MAX_AUDIO_BUFFER_MS` | `4000` | Advertised max buffered audio |
| `OPENLIVE_RATE_LIMIT_RECOMMENDED_IMAGE_FPS` | `1` | Advertised live image cadence |
| `OPENLIVE_RATE_LIMIT_MAX_INFLIGHT_RESPONSES` | `1` | Advertised concurrent response limit |
| `OPENLIVE_RESPONSE_CHUNK_CHARS` | `24` | Mock text chunk size for streaming |
| `OPENLIVE_FASTER_WHISPER_MODEL_SIZE` | `base` | Faster-Whisper model size or HF identifier |
| `OPENLIVE_FASTER_WHISPER_DEVICE` | `cpu` | Faster-Whisper device, for example `cpu` or `cuda` |
| `OPENLIVE_FASTER_WHISPER_COMPUTE_TYPE` | `int8` | Faster-Whisper compute type |
| `OPENLIVE_FASTER_WHISPER_BEAM_SIZE` | `5` | Faster-Whisper beam size |
| `OPENLIVE_FASTER_WHISPER_LANGUAGE` | `en` | Language hint; empty to auto-detect |
| `OPENLIVE_FASTER_WHISPER_VAD_FILTER` | `true` | Enable Faster-Whisper VAD filtering |
| `OPENLIVE_IMAGE_TO_TEXT_MODEL_ID` | `Salesforce/blip-image-captioning-base` | Hugging Face image-to-text model id |
| `OPENLIVE_IMAGE_TO_TEXT_DEVICE` | `cpu` | Vision device, for example `cpu` or `cuda` |
| `OPENLIVE_IMAGE_TO_TEXT_MAX_NEW_TOKENS` | `32` | Max caption tokens per frame |
| `OPENLIVE_QWEN_OMNI_MODEL_ID` | `Qwen/Qwen3-Omni-30B-A3B-Instruct` | Universal multimodal model id |
| `OPENLIVE_QWEN_OMNI_DEVICE_MAP` | `auto` | Hugging Face device map for universal mode |
| `OPENLIVE_QWEN_OMNI_DTYPE` | `auto` | Hugging Face dtype setting for universal mode |
| `OPENLIVE_QWEN_OMNI_ATTN_IMPLEMENTATION` | empty | Optional attention backend, for example `flash_attention_2` |
| `OPENLIVE_QWEN_OMNI_SPEAKER` | `Ethan` | Voice selection for universal-mode audio output |
| `OPENLIVE_QWEN_OMNI_USE_AUDIO_IN_VIDEO` | `true` | Whether Qwen3-Omni should read audio tracks from video inputs |
| `OPENLIVE_API_TOKENS` | empty | Comma-separated bearer tokens; if empty, auth is disabled |

## Example

```bash
export OPENLIVE_LOG_LEVEL=DEBUG
export OPENLIVE_RUNTIME_MODE=standard
export OPENLIVE_API_TOKENS=local-dev-token
python3 -m openlive
```

## Enable real STT with Faster-Whisper

Install the optional dependency:

```bash
python3 -m pip install -e '.[stt]'
```

Then configure:

```bash
export OPENLIVE_STT_PROVIDER=faster_whisper
export OPENLIVE_FASTER_WHISPER_MODEL_SIZE=tiny.en
export OPENLIVE_FASTER_WHISPER_DEVICE=cpu
export OPENLIVE_FASTER_WHISPER_COMPUTE_TYPE=int8
python3 -m openlive
```

## Enable semantic vision captions

Install the optional dependency:

```bash
python3 -m pip install -e '.[vision]'
```

Then configure:

```bash
export OPENLIVE_VISION_PROVIDER=transformers_image_to_text
export OPENLIVE_IMAGE_TO_TEXT_MODEL_ID=Salesforce/blip-image-captioning-base
export OPENLIVE_IMAGE_TO_TEXT_DEVICE=cpu
python3 -m openlive
```

With this enabled, recent camera frames are summarized into semantic captions before they enter the sliding reasoning context.

## Start in universal mode

`universal` mode switches the server to a shared `Qwen3-Omni` runtime so one model handles audio transcription plus multimodal response generation.

Install the published extras first:

```bash
python3 -m pip install -e '.[universal]'
```

Then install the additional dependencies required by the Qwen3-Omni model card:

```bash
python3 -m pip install git+https://github.com/huggingface/transformers
python3 -m pip install qwen-omni-utils
```

Make sure `ffmpeg` is installed, then run:

```bash
python3 -m openlive --mode universal
```

Useful optional environment variables:

```bash
export OPENLIVE_QWEN_OMNI_MODEL_ID=Qwen/Qwen3-Omni-30B-A3B-Instruct
export OPENLIVE_QWEN_OMNI_DEVICE_MAP=auto
export OPENLIVE_QWEN_OMNI_ATTN_IMPLEMENTATION=flash_attention_2
export OPENLIVE_QWEN_OMNI_SPEAKER=Ethan
```

## Authentication behavior

If `OPENLIVE_API_TOKENS` is empty, the WebSocket endpoint does not require authentication.

If `OPENLIVE_API_TOKENS` contains values, the client must send:

```text
Authorization: Bearer <token>
```

## Production notes

The reference implementation is development-friendly, but for production you should plan to externalize:

- session state
- model inference workers
- tracing exporters
- secrets management
- rate limiting and edge auth

The current config model is already structured so those concerns can be added without changing the API contract.
