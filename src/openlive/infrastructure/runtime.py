from __future__ import annotations

import time
import uuid
from collections.abc import Iterable
from typing import Any


def utc_timestamp_ms() -> int:
    return int(time.time() * 1000)


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def merge_dicts(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = merge_dicts(merged[key], value)
        else:
            merged[key] = value
    return merged


def chunk_text(text: str, size: int) -> list[str]:
    if not text:
        return []
    chunks: list[str] = []
    cursor = 0
    while cursor < len(text):
        end = min(cursor + size, len(text))
        if end < len(text):
            split = text.rfind(" ", cursor, end)
            if split > cursor:
                end = split + 1
        chunks.append(text[cursor:end])
        cursor = end
    return chunks


def flatten_text(parts: Iterable[str]) -> str:
    return "".join(parts).strip()
