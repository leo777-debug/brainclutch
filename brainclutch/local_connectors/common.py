from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Iterable

MAX_SOURCE_BYTES = 32 * 1024 * 1024


def read_source_bytes(path: Path) -> bytes:
    path = path.resolve(strict=True)
    if not path.is_file() or path.is_symlink():
        raise ValueError(f"source is not a regular file: {path}")
    size = path.stat().st_size
    if size > MAX_SOURCE_BYTES:
        raise ValueError(f"source exceeds the {MAX_SOURCE_BYTES // (1024 * 1024)} MiB Phase 2 limit: {path}")
    return path.read_bytes()


def decode_text(raw: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "utf-16"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def content_hash(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def canonical_json_bytes(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def to_timestamp(value: Any) -> str | None:
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(float(value), UTC).isoformat()
        except (OverflowError, OSError, ValueError):
            return None
    text = str(value).strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed.astimezone(UTC).isoformat()
    except ValueError:
        return text


def message_text(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        return "\n".join(part for item in value if (part := message_text(item))).strip()
    if isinstance(value, dict):
        for key in ("text", "content", "value"):
            if key in value:
                return message_text(value[key])
    return ""


def iter_regular_files(root: Path, extensions: Iterable[str], *, ignored_parts: set[str] | None = None):
    root = root.resolve(strict=True)
    allowed = {extension.lower() for extension in extensions}
    ignored_parts = ignored_parts or set()
    candidates = [root] if root.is_file() else root.rglob("*")
    for candidate in sorted(candidates, key=lambda item: str(item).lower()):
        if candidate.is_symlink() or not candidate.is_file():
            continue
        try:
            relative_parts = set(candidate.relative_to(root if root.is_dir() else root.parent).parts)
        except ValueError:
            continue
        if relative_parts & ignored_parts:
            continue
        if candidate.suffix.lower() in allowed:
            yield candidate
