# Operations

## Health and readiness

The service exposes:

- `GET /healthz`
- `GET /readyz`

Both return simple JSON payloads intended for container or platform probes.

## Metrics

Prometheus-compatible metrics are exposed at:

```text
GET /metrics
```

Current metrics include:

- total HTTP requests
- HTTP latency histogram
- active WebSocket connections
- total inbound and outbound WebSocket events
- response lifecycle counters
- protocol error counters

## Logging

Logs are structured JSON written to stdout. This aligns with 12-factor logging and makes the service friendly to:

- Docker logs
- Kubernetes logging pipelines
- hosted log aggregation systems

## Local runbook

Start the app:

```bash
python3 -m openlive
```

Run tests:

```bash
python3 -m pytest -q
```

## Deployment recommendations

For a production deployment, add:

- an ASGI process manager strategy appropriate for WebSockets
- sticky routing or externalized live session state
- real authentication and secret storage
- provider-specific inference workers or queues
- tracing if you want request-level spans across API and inference layers

## Extending observability

The current codebase includes logging and metrics by default. A common next step is to add OpenTelemetry exporters around:

- WebSocket session lifecycle
- STT, reasoning, vision, and TTS calls
- downstream model latency
- cancellation and barge-in timing

Those additions belong in the infrastructure layer so the application flow remains clean.
