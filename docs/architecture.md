# Architecture

## Design goals

The implementation follows the intent of `SPEC.md` while keeping the codebase easy to operate and extend:

- API and protocol handling are separated from model-serving logic
- runtime configuration is externalized through environment variables
- logs are written to stdout in structured JSON
- metrics are exposed over HTTP for scraping
- session state is isolated behind a store abstraction
- model backends are injected behind explicit service contracts

## Package layout

```text
src/openlive/
  api/
    app.py                  FastAPI app factory
    routes/http.py          health, readiness, metrics
    routes/live.py          WebSocket endpoint
  application/
    contracts.py            backend interfaces
    live_session.py         event routing and session orchestration
    response_pipeline.py    streaming text/audio response pipeline
  domain/
    errors.py               protocol and runtime error types
    models.py               event, session, and conversation models
  infrastructure/
    config.py               environment-driven settings
    logging.py              JSON logging setup
    observability.py        Prometheus metrics and middleware
    runtime.py              ids, timestamps, merge helpers
    store/in_memory.py      reference session store
    model_backends/
      factory.py            backend selection
      faster_whisper_backend.py real speech-to-text adapter
      mock.py               mock STT, vision, reasoning, and TTS
tests/
  test_app.py               HTTP and WebSocket integration tests
docs/
  *.md                      usage and operations documentation
```

## Runtime flow

1. The client connects to `/v1beta/live`.
2. The API route instantiates `LiveSessionService` for that connection.
3. `session.setup` creates a typed `SessionState` and persists it through the store adapter.
4. Audio, images, and conversation items are appended to session state through event handlers.
5. `response.create` or auto turn detection starts `ResponsePipeline`.
6. `ResponsePipeline` gathers multimodal context and calls the injected model bundle.
7. The pipeline emits streaming protocol events back to the WebSocket client.
8. Metrics and structured logs are emitted as side effects, not mixed into domain logic.

## Separation of concerns

### API layer

Responsible for:

- HTTP routing
- WebSocket transport
- JSON serialization
- authentication boundary
- translating exceptions into protocol `error` events

Not responsible for:

- deciding how a live session behaves internally
- building model prompts
- transcribing or synthesizing audio

### Application layer

Responsible for:

- session lifecycle
- protocol event dispatch
- response cancellation and barge-in
- silence timer scheduling
- orchestration of model-serving steps

Not responsible for:

- HTTP details
- raw configuration loading
- provider-specific SDK wiring

### Domain layer

Responsible for:

- protocol data structures
- session state shape
- domain-specific error types

### Infrastructure layer

Responsible for:

- environment config
- logging and metrics
- state storage implementation
- provider adapters
- time and id helpers

## 12-factor mapping

### 1. Codebase

Single repo, single deployable service, explicit package boundaries.

### 2. Dependencies

Declared in `pyproject.toml`.

### 3. Config

Runtime settings live in environment variables, loaded via `pydantic-settings`.

### 4. Backing services

Session storage and model providers are abstractions that can be replaced without changing the API layer.

### 5. Build, release, run

Install, configure, and run are separate steps.

### 6. Processes

The app itself is stateless except for in-process live sessions. For horizontal scale, replace the in-memory store and coordinate sticky sessions or an external session manager.

### 7. Port binding

The service self-hosts over HTTP/WebSocket through FastAPI/Uvicorn.

### 8. Concurrency

Each WebSocket connection is handled independently, and response generation runs in its own async task.

### 9. Disposability

Connections can be canceled quickly, and active responses are interruptible.

### 10. Dev/prod parity

The same service entrypoint is used locally and in deployment; only the environment changes.

### 11. Logs

Structured JSON logs go to stdout.

### 12. Admin processes

Operational checks are exposed as HTTP probes and test commands rather than ad hoc code paths.

## Replacing reference components

These are the main extension points:

- `SpeechToTextService`
- `VisionService`
- `ReasoningService`
- `TextToSpeechService`
- `InMemorySessionStore`

Swap them at the infrastructure layer and keep the application and API layers unchanged.
