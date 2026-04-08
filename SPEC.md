# Open Live API Spec

Version: 0.1  
Status: Draft  
Purpose: An open-model, Gemini-Live-compatible API for real-time multimodal interaction using WebSockets.

## 1. Goals

This spec defines a low-latency, stateful WebSocket API that mirrors the core behavior of Google Gemini Live while allowing an implementation backed by open models.

Primary goals:
- Real-time bidirectional interaction over a single WebSocket session
- Input modalities: audio, images, text
- Output modalities: audio, text
- Interruptible responses (barge-in)
- Optional input and output transcription
- Session state retained across turns
- Compatibility-friendly event model inspired by Gemini Live

Non-goals:
- Binary compatibility with Google SDKs
- Exact wire compatibility with undocumented Google internal messages
- Full video streaming at high FPS

## 2. Reference behavior to match

This API is designed to replicate the documented Gemini Live interaction model:
- Stateful WebSocket session
- Audio, image, and text input
- Audio output, with optional text transcript
- Support for interruption/barge-in
- Server-to-server or client-to-server operation
- Sparse image updates rather than dense video streaming

## 3. Recommended open-model backend

The protocol is model-agnostic. A reference implementation may use:

### 3.1 Single-model path
- `Qwen2.5-Omni` as the main multimodal model

### 3.2 Modular path
- Speech-to-text: `Whisper` or another streaming ASR
- Vision encoder: `SigLIP`, `CLIP`, or a lightweight VLM encoder
- Reasoning model: `Qwen2.5-VL`, `Gemma`, `Mistral`, or similar
- Text-to-speech: open TTS engine such as `Kokoro`, `Piper`, or `Coqui TTS`

The protocol does not require any specific model family.

## 4. Transport

### 4.1 Endpoint

```text
wss://{host}/v1beta/live
```

### 4.2 Query parameters

```text
model={model_id}
```

Example:

```text
wss://api.example.com/v1beta/live?model=qwen2.5-omni
```

### 4.3 Authentication

Use one of:
- `Authorization: Bearer <token>`
- Ephemeral session token issued by backend

### 4.4 Connection properties

- Protocol: secure WebSocket (WSS)
- Session type: stateful
- One conversation per WebSocket connection
- Messages are UTF-8 JSON
- Media payloads are base64-encoded unless a future binary-frame extension is enabled

## 5. Media requirements

### 5.1 Input modalities
- Audio: raw PCM 16-bit, 16 kHz, mono, little-endian
- Images: JPEG
- Text: UTF-8 strings

### 5.2 Output modalities
- Audio: raw PCM 16-bit, 24 kHz, mono, little-endian
- Text: UTF-8 strings

### 5.3 Recommended operating profile
- Audio chunk size: 20 ms to 100 ms per client event
- Image cadence: up to 1 FPS for live vision updates
- Text input: event-driven

## 6. Session lifecycle

### 6.1 Open
Client opens WebSocket.

### 6.2 Setup
Client sends `session.setup` as the first message.

### 6.3 Stream
Client sends media and text incrementally.

### 6.4 Generate
Server may respond continuously, or only after a client `response.create` event depending on turn mode.

### 6.5 Interrupt
Client may send `response.cancel` or begin new speech; server should stop current generation.

### 6.6 Close
Either side may close normally. Server should send a final `session.closed` when possible.

## 7. Turn model

Two turn modes are supported.

### 7.1 Auto turn mode
The server performs voice activity detection and automatically decides when to respond.

### 7.2 Manual turn mode
The client streams media and explicitly asks for a response via `response.create`.

## 8. Event envelope

Every JSON message uses this envelope:

```json
{
  "type": "event.type",
  "event_id": "evt_123",
  "timestamp_ms": 1775635200000,
  "session_id": "sess_123",
  "response_id": "resp_123",
  "data": {}
}
```

Fields:
- `type`: required string
- `event_id`: optional but recommended unique client/server event id
- `timestamp_ms`: optional unix timestamp in ms
- `session_id`: server-assigned after setup
- `response_id`: included for response-stream events
- `data`: event payload

## 9. Client-to-server events

### 9.1 `session.setup`
Sent first. Creates or configures the live session.

```json
{
  "type": "session.setup",
  "event_id": "evt_setup_1",
  "data": {
    "session": {
      "model": "qwen2.5-omni",
      "instructions": "You are a helpful live assistant.",
      "voice": {
        "name": "default"
      },
      "audio": {
        "input": {
          "encoding": "pcm_s16le",
          "sample_rate_hz": 16000,
          "channels": 1
        },
        "output": {
          "encoding": "pcm_s16le",
          "sample_rate_hz": 24000,
          "channels": 1
        }
      },
      "generation": {
        "modalities": ["audio", "text"],
        "temperature": 0.7,
        "max_output_tokens": 512
      },
      "transcription": {
        "input_audio": true,
        "output_audio": true
      },
      "turn_detection": {
        "mode": "auto",
        "silence_duration_ms": 700,
        "prefix_padding_ms": 300
      },
      "tools": [],
      "metadata": {
        "client": "web-demo"
      }
    }
  }
}
```

### 9.2 `session.update`
Updates mutable session config.

```json
{
  "type": "session.update",
  "data": {
    "session": {
      "instructions": "Answer briefly.",
      "generation": {
        "temperature": 0.3
      }
    }
  }
}
```

### 9.3 `input_audio_buffer.append`
Appends audio bytes to the current input buffer.

```json
{
  "type": "input_audio_buffer.append",
  "data": {
    "audio": "<base64 pcm16 16khz mono chunk>"
  }
}
```

### 9.4 `input_audio_buffer.commit`
Signals that buffered audio should be sealed into the current turn in manual mode.

```json
{
  "type": "input_audio_buffer.commit",
  "data": {}
}
```

### 9.5 `input_audio_buffer.clear`
Clears uncommitted input audio.

```json
{
  "type": "input_audio_buffer.clear",
  "data": {}
}
```

### 9.6 `input_image.append`
Sends a live image frame.

```json
{
  "type": "input_image.append",
  "data": {
    "image": {
      "mime_type": "image/jpeg",
      "data": "<base64 jpeg>"
    },
    "timestamp_ms": 1775635201234
  }
}
```

### 9.7 `conversation.item.create`
Adds a text or structured item to the conversation.

```json
{
  "type": "conversation.item.create",
  "data": {
    "item": {
      "id": "item_1",
      "role": "user",
      "content": [
        {
          "type": "input_text",
          "text": "What am I holding?"
        }
      ]
    }
  }
}
```

### 9.8 `response.create`
Requests generation in manual turn mode.

```json
{
  "type": "response.create",
  "data": {
    "response": {
      "modalities": ["audio", "text"],
      "instructions": "Respond conversationally.",
      "conversation": "default"
    }
  }
}
```

### 9.9 `response.cancel`
Cancels the active response, used for barge-in or explicit stop.

```json
{
  "type": "response.cancel",
  "data": {
    "response_id": "resp_123"
  }
}
```

### 9.10 `tool.result`
Returns tool output to the model after a tool request.

```json
{
  "type": "tool.result",
  "data": {
    "tool_call_id": "tool_1",
    "output": {
      "status": "ok",
      "result": "Sunny and 68F"
    }
  }
}
```

## 10. Server-to-client events

### 10.1 `session.created`
Acknowledges setup.

```json
{
  "type": "session.created",
  "session_id": "sess_123",
  "data": {
    "session": {
      "id": "sess_123",
      "model": "qwen2.5-omni",
      "turn_detection": {
        "mode": "auto"
      }
    }
  }
}
```

### 10.2 `session.updated`
Confirms updated session config.

### 10.3 `input_audio_buffer.speech_started`
Server-detected start of user speech.

```json
{
  "type": "input_audio_buffer.speech_started",
  "data": {
    "offset_ms": 120
  }
}
```

### 10.4 `input_audio_buffer.speech_stopped`
Server-detected end of speech.

```json
{
  "type": "input_audio_buffer.speech_stopped",
  "data": {
    "offset_ms": 2240
  }
}
```

### 10.5 `conversation.item.created`
Confirms item persistence in conversation state.

### 10.6 `conversation.item.input_audio_transcription.completed`
Transcript for user audio.

```json
{
  "type": "conversation.item.input_audio_transcription.completed",
  "data": {
    "item_id": "item_audio_1",
    "transcript": "What am I holding?"
  }
}
```

### 10.7 `response.created`
Starts a new server response.

```json
{
  "type": "response.created",
  "response_id": "resp_123",
  "data": {
    "response": {
      "id": "resp_123",
      "status": "in_progress",
      "modalities": ["audio", "text"]
    }
  }
}
```

### 10.8 `response.output_text.delta`
Incremental text tokens.

```json
{
  "type": "response.output_text.delta",
  "response_id": "resp_123",
  "data": {
    "delta": "It looks like a screwdriver"
  }
}
```

### 10.9 `response.output_text.done`
End of text stream.

```json
{
  "type": "response.output_text.done",
  "response_id": "resp_123",
  "data": {
    "text": "It looks like a screwdriver."
  }
}
```

### 10.10 `response.output_audio.delta`
Incremental output audio.

```json
{
  "type": "response.output_audio.delta",
  "response_id": "resp_123",
  "data": {
    "audio": "<base64 pcm16 24khz mono chunk>"
  }
}
```

### 10.11 `response.output_audio.done`
End of audio stream.

```json
{
  "type": "response.output_audio.done",
  "response_id": "resp_123",
  "data": {}
}
```

### 10.12 `response.output_audio_transcript.delta`
Incremental transcript of generated speech.

```json
{
  "type": "response.output_audio_transcript.delta",
  "response_id": "resp_123",
  "data": {
    "delta": "It looks like"
  }
}
```

### 10.13 `response.output_audio_transcript.done`
Final transcript for generated speech.

```json
{
  "type": "response.output_audio_transcript.done",
  "response_id": "resp_123",
  "data": {
    "transcript": "It looks like a screwdriver."
  }
}
```

### 10.14 `response.completed`
Final response completion event.

```json
{
  "type": "response.completed",
  "response_id": "resp_123",
  "data": {
    "response": {
      "id": "resp_123",
      "status": "completed"
    }
  }
}
```

### 10.15 `response.canceled`
Returned when a response is interrupted.

```json
{
  "type": "response.canceled",
  "response_id": "resp_123",
  "data": {
    "reason": "barge_in"
  }
}
```

### 10.16 `tool.call`
Server requests a tool invocation.

```json
{
  "type": "tool.call",
  "response_id": "resp_123",
  "data": {
    "tool_call_id": "tool_1",
    "name": "get_weather",
    "arguments": {
      "location": "New York"
    }
  }
}
```

### 10.17 `error`
Non-fatal or fatal protocol/runtime errors.

```json
{
  "type": "error",
  "data": {
    "code": "invalid_event",
    "message": "Unknown event type",
    "fatal": false
  }
}
```

### 10.18 `session.closed`
Session termination notification.

## 11. Conversation item schema

```json
{
  "id": "item_1",
  "role": "user",
  "status": "completed",
  "content": [
    {
      "type": "input_text",
      "text": "Describe what you see."
    }
  ]
}
```

Supported content parts:
- `input_text`
- `input_audio`
- `input_image`
- `output_text`
- `output_audio`
- `tool_call`
- `tool_result`

## 12. Barge-in behavior

To match live-assistant behavior, interruption is first-class.

Rules:
1. If user speech starts while server audio is streaming, server should stop generation as soon as practical.
2. Server emits `response.canceled` with reason `barge_in`.
3. Client should stop playback of buffered assistant audio immediately.
4. Newly received user audio becomes part of the next active turn.

## 13. Turn detection rules

### Auto mode
- Server uses VAD.
- On speech end plus silence timeout, server may automatically create a response.

### Manual mode
- Server never auto-responds.
- Client must send `response.create`.

## 14. State model

The server maintains:
- Session config
- Conversation history
- Current input audio buffer
- Latest image frame(s) or visual summary window
- Active response state
- Tool call state

Recommended visual memory policy:
- Keep latest frame plus up to N recent frames
- Prefer replacing stale frames over unbounded accumulation

## 15. Error model

Standard error codes:
- `unauthorized`
- `invalid_event`
- `invalid_payload`
- `unsupported_media_format`
- `rate_limited`
- `session_not_initialized`
- `response_not_found`
- `tool_call_not_found`
- `internal_error`
- `model_overloaded`

Fatal errors should be followed by socket close.

## 16. Backpressure and flow control

The server may emit:

```json
{
  "type": "rate_limits.updated",
  "data": {
    "max_audio_buffer_ms": 4000,
    "recommended_image_fps": 1,
    "max_inflight_responses": 1
  }
}
```

Client guidance:
- Do not send images above negotiated cadence
- Pause upload if server signals overload
- Prefer dropping stale video frames instead of queueing them

## 17. Idempotency and ordering

- Events are processed in receive order per connection
- `event_id` may be used for deduplication
- `session.setup` must occur before any media or generation events
- `response.cancel` is best-effort

## 18. Tool use

Tools are declared in `session.setup`.

Example:

```json
{
  "name": "get_weather",
  "description": "Get current weather",
  "parameters": {
    "type": "object",
    "properties": {
      "location": { "type": "string" }
    },
    "required": ["location"]
  }
}
```

Tool flow:
1. Server emits `tool.call`
2. Client/backend executes tool
3. Client/backend returns `tool.result`
4. Server resumes response generation

## 19. Compatibility profile vs Gemini Live

This spec intentionally mirrors Gemini Live in the following ways:
- WebSocket-first, stateful session
- Audio + image + text input
- Audio + text output
- Real-time interaction model
- Interruptibility
- Optional transcriptions
- Tool calling
- Sparse image cadence suitable for live camera use

This spec intentionally differs in these ways:
- Open-model backend instead of Gemini models
- Public, explicit event names and JSON schema
- Optional modular backend path instead of a single proprietary model family
- Base64 media transport in the baseline spec for implementation simplicity

## 20. Example end-to-end flow

### 20.1 Setup
Client connects and sends `session.setup`.

### 20.2 Live audio stream
Client sends repeated `input_audio_buffer.append` messages.

### 20.3 Live vision
Client sends `input_image.append` once per second.

### 20.4 Auto transcript
Server emits `conversation.item.input_audio_transcription.completed`.

### 20.5 Response
Server emits:
- `response.created`
- `response.output_text.delta`
- `response.output_audio.delta`
- `response.output_audio_transcript.delta`
- `response.completed`

### 20.6 Interruption
User speaks over assistant.
Server emits:
- `input_audio_buffer.speech_started`
- `response.canceled`

## 21. Minimal client pseudocode

```javascript
const ws = new WebSocket("wss://api.example.com/v1beta/live?model=qwen2.5-omni", [], {
  headers: { Authorization: `Bearer ${token}` }
});

ws.onopen = () => {
  ws.send(JSON.stringify({
    type: "session.setup",
    data: {
      session: {
        model: "qwen2.5-omni",
        generation: { modalities: ["audio", "text"] },
        transcription: { input_audio: true, output_audio: true },
        turn_detection: { mode: "auto" },
        audio: {
          input: { encoding: "pcm_s16le", sample_rate_hz: 16000, channels: 1 },
          output: { encoding: "pcm_s16le", sample_rate_hz: 24000, channels: 1 }
        }
      }
    }
  }));
};

function sendAudioChunk(base64Pcm) {
  ws.send(JSON.stringify({
    type: "input_audio_buffer.append",
    data: { audio: base64Pcm }
  }));
}

function sendFrame(base64Jpeg) {
  ws.send(JSON.stringify({
    type: "input_image.append",
    data: {
      image: { mime_type: "image/jpeg", data: base64Jpeg },
      timestamp_ms: Date.now()
    }
  }));
}

function sendText(text) {
  ws.send(JSON.stringify({
    type: "conversation.item.create",
    data: {
      item: {
        role: "user",
        content: [{ type: "input_text", text }]
      }
    }
  }));
}
```

## 22. Implementation notes

### 22.1 Server pipeline
Recommended internal pipeline:
- WebSocket session manager
- Input audio ring buffer
- VAD + ASR
- Vision frame sampler / deduplicator
- Multimodal context builder
- LLM/VLM inference worker
- TTS worker
- Response streamer

### 22.2 Suggested internal simplification
For a first implementation:
- Convert live audio to text using ASR
- Use latest JPEG frame as visual context
- Build a textual multimodal prompt for the reasoning model
- Stream text first, then TTS audio

This is simpler than end-to-end native audio generation while preserving the same external API behavior.

## 23. Future extensions

Possible future additions:
- Binary WebSocket frames for audio/image transport
- WebRTC transport profile
- Structured output mode
- Native multimodal embeddings endpoint for memory/retrieval
- Video segment events instead of image snapshots

## 24. Summary

This spec defines an open, implementable live multimodal API that preserves the core developer-facing behavior of Gemini Live:
- one stateful WebSocket session
- real-time audio, image, and text input
- streaming audio and text output
- interruption support
- transcription support
- tool calling support

It is designed so a low-resolution, slower, simpler open-model system can expose nearly the same product-level interface and UX.
