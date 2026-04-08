from __future__ import annotations

import argparse
import asyncio
import base64
import json
import subprocess
from pathlib import Path

import websockets


def convert_mp3_to_pcm16(input_path: Path) -> bytes:
    command = [
        "ffmpeg",
        "-v",
        "error",
        "-i",
        str(input_path),
        "-f",
        "s16le",
        "-acodec",
        "pcm_s16le",
        "-ac",
        "1",
        "-ar",
        "16000",
        "pipe:1",
    ]
    result = subprocess.run(command, check=True, capture_output=True)
    return result.stdout


async def run(ws_url: str, fixture: Path) -> int:
    pcm_audio = convert_mp3_to_pcm16(fixture)
    chunk_size = 3200  # 100 ms of 16 kHz mono PCM16

    async with websockets.connect(ws_url, max_size=4 * 1024 * 1024) as websocket:
        await websocket.send(
            json.dumps(
                {
                    "type": "session.setup",
                    "data": {
                        "session": {
                            "instructions": "You are a concise live demo assistant.",
                            "turn_detection": {"mode": "manual"},
                            "generation": {"modalities": ["text"]},
                            "transcription": {
                                "input_audio": True,
                                "output_audio": False,
                            },
                        }
                    },
                }
            )
        )

        session_created = json.loads(await websocket.recv())
        rate_limits = json.loads(await websocket.recv())

        if session_created["type"] != "session.created":
            raise RuntimeError(f"Unexpected first event: {session_created}")
        if rate_limits["type"] != "rate_limits.updated":
            raise RuntimeError(f"Unexpected second event: {rate_limits}")

        for index in range(0, len(pcm_audio), chunk_size):
            chunk = pcm_audio[index:index + chunk_size]
            await websocket.send(
                json.dumps(
                    {
                        "type": "input_audio_buffer.append",
                        "data": {
                            "audio": base64.b64encode(chunk).decode("utf-8"),
                        },
                    }
                )
            )
            await asyncio.sleep(0.01)

        await websocket.send(
            json.dumps({"type": "input_audio_buffer.commit", "data": {}})
        )
        await websocket.send(
            json.dumps(
                {
                    "type": "response.create",
                    "data": {
                        "response": {
                            "modalities": ["text"],
                            "instructions": "Answer briefly and conversationally.",
                            "conversation": "default",
                        }
                    },
                }
            )
        )

        events: list[dict] = []
        while True:
            event = json.loads(await websocket.recv())
            events.append(event)
            if event["type"] == "response.completed":
                break

    transcription = next(
        (
            event["data"]["transcript"]
            for event in events
            if event["type"] == "conversation.item.input_audio_transcription.completed"
        ),
        None,
    )
    final_text = next(
        (
            event["data"]["text"]
            for event in events
            if event["type"] == "response.output_text.done"
        ),
        None,
    )
    cancellations = [
        event for event in events if event["type"] == "response.canceled"
    ]

    print(f"fixture={fixture}")
    print(f"ws_url={ws_url}")
    print(f"events={[event['type'] for event in events]}")
    print(f"transcription={transcription}")
    print(f"response_text={final_text}")

    if cancellations:
        raise RuntimeError(f"Unexpected cancellations: {cancellations}")
    if not transcription:
        raise RuntimeError("No input audio transcription was returned.")
    if not final_text:
        raise RuntimeError("No final response text was returned.")

    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run a real WebSocket E2E check using an MP3 audio fixture."
    )
    parser.add_argument(
        "--ws-url",
        default="ws://127.0.0.1:8000/v1beta/live?model=qwen2.5-omni",
        help="Target OpenLive websocket URL.",
    )
    parser.add_argument(
        "--fixture",
        default="tests/fixture/test.mp3",
        help="Path to the MP3 fixture to stream as audio input.",
    )
    args = parser.parse_args()

    return asyncio.run(run(args.ws_url, Path(args.fixture)))


if __name__ == "__main__":
    raise SystemExit(main())
