# Protocol Guide

This document explains how to use the implemented API surface in this repository. The canonical source remains `SPEC.md`.

## Endpoint

```text
ws://localhost:8000/v1beta/live?model=qwen2.5-omni
```

For TLS deployments, use `wss://`.

## Message envelope

Every message is JSON with the event envelope:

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

## Supported client events

The reference implementation handles:

- `session.setup`
- `session.update`
- `input_audio_buffer.append`
- `input_audio_buffer.commit`
- `input_audio_buffer.clear`
- `input_image.append`
- `conversation.item.create`
- `response.create`
- `response.cancel`
- `tool.result`

## Supported server events

The reference implementation emits:

- `session.created`
- `session.updated`
- `rate_limits.updated`
- `input_audio_buffer.speech_started`
- `input_audio_buffer.speech_stopped`
- `conversation.item.created`
- `conversation.item.input_audio_transcription.completed`
- `response.created`
- `response.output_text.delta`
- `response.output_text.done`
- `response.output_audio.delta`
- `response.output_audio.done`
- `response.output_audio_transcript.delta`
- `response.output_audio_transcript.done`
- `response.completed`
- `response.canceled`
- `error`

## Manual turn example

1. Send `session.setup` with `turn_detection.mode = manual`
2. Send `conversation.item.create` with user text
3. Send `response.create`
4. Read streaming response events until `response.completed`

## Audio turn example

1. Send `session.setup`
2. Stream base64 PCM with `input_audio_buffer.append`
3. Either:
   - wait for auto silence handling in `auto` mode
   - or send `input_audio_buffer.commit`
4. Read transcription and response events

## Current behavior notes

The reference backend intentionally follows the simplified implementation notes from `SPEC.md`:

- audio is transcribed first
- the latest image frame is converted into textual visual context
- text is generated first
- synthetic PCM is streamed after text

That keeps the wire contract stable while the model stack remains swappable.

## Error handling

Protocol issues are returned as `error` events with codes such as:

- `invalid_event`
- `invalid_payload`
- `session_not_initialized`
- `response_not_found`
- `unauthorized`

Fatal auth failures close the socket.
