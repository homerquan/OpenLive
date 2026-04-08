# Getting Started

## What this project is

OpenLive is a Python reference implementation of the live multimodal WebSocket API described in `SPEC.md`.

The current implementation is intentionally split into:

- an API layer for HTTP and WebSocket concerns
- an application layer for session orchestration and response streaming
- a domain layer for protocol models and errors
- an infrastructure layer for config, logging, metrics, storage, and model adapters

The default runtime mode is `standard`, which keeps API orchestration separate from STT, vision, reasoning, and TTS adapters. An experimental `universal` mode is also available for running a single Qwen3-Omni model across multimodal input and output.

## Requirements

- Python 3.11 or newer

## Install

```bash
python3 -m pip install -e '.[dev]'
```

## Configure

Copy the example environment file if you want local overrides:

```bash
cp .env.example .env
```

All runtime config is environment-driven. See [Configuration](configuration.md) for the full list.

## Run the API

Use either entrypoint:

```bash
python3 -m openlive
```

or

```bash
uvicorn openlive.main:create_app --factory --host 0.0.0.0 --port 8000
```

## Development checks

Run the test suite:

```bash
python3 -m pytest -q
```

## Quick API smoke test

HTTP probes:

```bash
curl http://localhost:8000/healthz
curl http://localhost:8000/readyz
curl http://localhost:8000/metrics
```

WebSocket endpoint:

```text
ws://localhost:8000/v1beta/live?model=qwen2.5-omni
```

Sample UI:

```text
./openlive-sample-ui
```

The sample UI is a separate Node.js app so frontend demo code stays isolated from the Python backend.

## Minimal client example

```python
import json
import websocket

ws = websocket.create_connection("ws://localhost:8000/v1beta/live?model=qwen2.5-omni")

ws.send(json.dumps({
    "type": "session.setup",
    "data": {
        "session": {
            "turn_detection": {"mode": "manual"},
            "generation": {"modalities": ["audio", "text"]}
        }
    }
}))

print(ws.recv())
print(ws.recv())

ws.send(json.dumps({
    "type": "conversation.item.create",
    "data": {
        "item": {
            "role": "user",
            "content": [{"type": "input_text", "text": "Hello from the client"}]
        }
    }
}))

print(ws.recv())

ws.send(json.dumps({
    "type": "response.create",
    "data": {
        "response": {
            "modalities": ["audio", "text"],
            "instructions": "Answer briefly."
        }
    }
}))

while True:
    message = json.loads(ws.recv())
    print(message["type"])
    if message["type"] == "response.completed":
        break
```

## Next step: replace the mock backend

To plug in real providers, keep the WebSocket and session flow intact and replace the implementations returned by `openlive.infrastructure.model_backends.factory.build_model_bundle`.
