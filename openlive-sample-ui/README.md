# OpenLive Sample UI

This is a standalone Node.js sample client for the OpenLive WebSocket API.

It is intentionally separate from the Python backend so demo UI code does not mix with service code.

## Features

- mobile-first layout
- back camera preview and frame upload
- microphone streaming
- text input
- streamed text and audio playback from `/v1beta/live`

## Run

Install dependencies:

```bash
cd openlive-sample-ui
npm install
```

Start the sample UI:

```bash
npm start
```

By default it serves at:

```text
http://localhost:3000
```

## Configure the API target

Environment variables:

```bash
PORT=3000
OPENLIVE_PROXY_TARGET=http://localhost:8000
```

Example:

```bash
OPENLIVE_PROXY_TARGET=http://127.0.0.1:8000 \
npm start
```

The sample UI proxies `/v1beta/live` and selected health endpoints through the Node server, so the browser can stay on the same origin as the UI.

## Notes

- Open the UI on a phone for the best back-camera experience.
- The demo uses manual voice turns for predictability: tap `Start Mic`, speak, then tap `Send Voice Turn`.
