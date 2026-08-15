from __future__ import annotations

import csv
import io
import json
import re
from datetime import UTC
from email.utils import parsedate_to_datetime
from itertools import islice
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from ..connectors import BrainclutchConnector, ConnectorManifest
from ..models import ImportedObservation, ImportedRecord
from .common import canonical_json_bytes, content_hash, decode_text, iter_regular_files, read_source_bytes, to_timestamp

MAX_SOCIAL_POSTS = 10_000
MAX_SOCIAL_TEXT_CHARS = 100_000
MAX_SOCIAL_JSON_DEPTH = 64
MAX_SOCIAL_JSON_NODES = 200_000
SOCIAL_EXTENSIONS = frozenset({".json", ".js", ".csv"})
SOCIAL_MARKERS = frozenset({"tweet", "tweets", "post", "posts", "status", "statuses", "shares"})
MENTION = re.compile(r"(?<![\w])[@#][\w.-]{1,64}", re.UNICODE)


def _clean(value: object, limit: int) -> str:
    return str(value or "").replace("\x00", "").strip()[:limit]


def _load_payload(source: Path, raw: bytes) -> Any:
    text = decode_text(raw)
    if source.suffix.lower() == ".csv":
        return list(islice(csv.DictReader(io.StringIO(text)), MAX_SOCIAL_POSTS))
    if source.suffix.lower() == ".js":
        starts = [position for position in (text.find("["), text.find("{")) if position >= 0]
        if not starts:
            raise ValueError("social JavaScript export does not contain JSON data")
        text = text[min(starts):].strip().removesuffix(";")
    try:
        payload = json.loads(text)
    except (json.JSONDecodeError, RecursionError) as error:
        raise ValueError("social export is not bounded valid JSON or CSV") from error
    stack: list[tuple[Any, int]] = [(payload, 0)]
    nodes = 0
    while stack:
        value, depth = stack.pop()
        nodes += 1
        if depth > MAX_SOCIAL_JSON_DEPTH or nodes > MAX_SOCIAL_JSON_NODES:
            raise ValueError("social export is not bounded valid JSON or CSV")
        if isinstance(value, dict):
            stack.extend((item, depth + 1) for item in value.values())
        elif isinstance(value, list):
            stack.extend((item, depth + 1) for item in value)
    return payload


def _social_files(source: Path):
    resolved = source.resolve(strict=True)
    if resolved.is_file():
        if resolved.suffix.lower() in SOCIAL_EXTENSIONS:
            yield resolved
        return
    for candidate in iter_regular_files(resolved, SOCIAL_EXTENSIONS):
        if any(marker in candidate.stem.lower() for marker in SOCIAL_MARKERS):
            yield candidate


def _candidate_items(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [item for item in payload[:MAX_SOCIAL_POSTS] if isinstance(item, dict)]
    if not isinstance(payload, dict):
        return []
    for key in ("tweets", "posts", "statuses", "shares", "items", "data"):
        value = payload.get(key)
        if isinstance(value, list):
            return [item for item in value[:MAX_SOCIAL_POSTS] if isinstance(item, dict)]
    return [payload]


def _expanded_items(payload: Any) -> list[dict[str, Any]]:
    expanded: list[dict[str, Any]] = []
    for candidate in _candidate_items(payload):
        wrapper = candidate.get("tweet") or candidate.get("post") or candidate.get("status")
        if isinstance(wrapper, dict):
            expanded.append(wrapper)
            continue
        media = candidate.get("media")
        if isinstance(media, list):
            for item in media:
                if isinstance(item, dict):
                    expanded.append({**candidate, **item, "media": None})
            continue
        expanded.append(candidate)
        if len(expanded) >= MAX_SOCIAL_POSTS:
            break
    return expanded[:MAX_SOCIAL_POSTS]


def _platform(source: Path, items: list[dict[str, Any]]) -> str:
    name = source.name.lower()
    keys = {str(key).lower() for item in items[:20] for key in item}
    if "tweet" in name or {"full_text", "id_str"} & keys:
        return "x-twitter"
    if "instagram" in str(source).lower() or {"creation_timestamp", "taken_at"} & keys:
        return "instagram"
    if "linkedin" in str(source).lower() or {"sharecommentary", "sharelink", "sharemediaurl"} & keys:
        return "linkedin"
    return "social"


def _post_text(item: dict[str, Any]) -> str:
    for key in ("full_text", "text", "content", "caption", "title", "ShareCommentary", "Commentary"):
        value = item.get(key)
        if isinstance(value, (str, int, float)) and _clean(value, MAX_SOCIAL_TEXT_CHARS):
            return _clean(value, MAX_SOCIAL_TEXT_CHARS)
    return ""


def _post_timestamp(item: dict[str, Any]) -> str | None:
    for key in ("created_at", "timestamp", "creation_timestamp", "taken_at", "Date"):
        if key in item:
            value = item.get(key)
            timestamp = to_timestamp(value)
            if timestamp == str(value).strip():
                try:
                    parsed = parsedate_to_datetime(str(value))
                    if parsed.tzinfo is None:
                        parsed = parsed.replace(tzinfo=UTC)
                    return parsed.astimezone(UTC).isoformat()
                except (TypeError, ValueError, OverflowError):
                    pass
            return timestamp
    return None


def _post_url(item: dict[str, Any]) -> str | None:
    for key in ("url", "permalink", "link", "SharedUrl", "ShareLink"):
        value = _clean(item.get(key), 4096)
        if not value:
            continue
        try:
            parsed = urlsplit(value)
            if parsed.scheme.lower() in {"http", "https"} and parsed.hostname:
                return value
        except ValueError:
            continue
    return None


def looks_like_social_payload(payload: Any, source: Path) -> bool:
    name = source.stem.lower()
    if any(marker in name for marker in SOCIAL_MARKERS):
        return bool(_candidate_items(payload))
    items = _candidate_items(payload)
    return any(
        any(key in item for key in ("full_text", "caption", "ShareCommentary", "creation_timestamp"))
        for item in items[:20]
    )


class SocialExportConnector(BrainclutchConnector):
    manifest = ConnectorManifest(
        id="social-export",
        name="Social Data Export",
        version="1.0.0",
        network_required=False,
        filesystem_read=True,
    )

    def __init__(self, source: Path):
        self.source = Path(source)

    async def validate(self) -> None:
        if self.source.is_symlink():
            raise ValueError("symlink sources are not supported")
        resolved = self.source.resolve(strict=True)
        if not (resolved.is_file() or resolved.is_dir()):
            raise ValueError("social source must be a JSON, JavaScript, CSV, or export directory")
        if not any(_social_files(resolved)):
            raise ValueError("social source contains no supported JSON, JavaScript, or CSV files")

    async def enumerate(self):
        for path in _social_files(self.source):
            yield path

    async def read(self, source: Path) -> tuple[ImportedRecord, ...]:
        raw = read_source_bytes(source)
        payload = _load_payload(source, raw)
        items = _expanded_items(payload)
        platform = _platform(source, items)
        records: list[ImportedRecord] = []
        for index, item in enumerate(items):
            text = _post_text(item)
            if not text:
                continue
            timestamp = _post_timestamp(item)
            url = _post_url(item)
            safe_item = {
                "platform": platform,
                "text": text,
                "timestamp": timestamp,
                "url": url,
                "source_index": index,
            }
            evidence = canonical_json_bytes(safe_item)
            digest = content_hash(evidence)
            external_id = _clean(item.get("id_str") or item.get("id") or item.get("uri"), 1000) or digest[:24]
            mentions = sorted(set(MENTION.findall(text)))[:100]
            day = timestamp[:10] if timestamp else "unknown-date"
            records.append(ImportedRecord(
                connector_id=self.manifest.id,
                source_type="social_post",
                source_uri=f"{source.resolve().as_uri()}#post={digest[:24]}",
                title=f"{platform.replace('-', '/').title()} post · {day}",
                summary=f"Read-only {platform} export post",
                content_hash=digest,
                evidence_bytes=evidence,
                evidence_extension=".json",
                observations=(ImportedObservation(
                    text=f"{text}\n{url}" if url else text,
                    timestamp=timestamp,
                    structured_metadata={"platform": platform, "url": url, "post_id": external_id},
                    entity_mentions=mentions,
                    importance=0.5,
                ),),
                external_id=external_id,
                original_timestamp=timestamp,
                session_id=f"social:{platform}:{day}",
                raw_metadata={"export_file": source.name, "platform": platform, "source_index": index},
            ))
        if not records:
            raise ValueError("social export contains no recognizable posts")
        return tuple(records)

    async def health_check(self) -> dict[str, object]:
        try:
            await self.validate()
            return {"status": "ok", "network": "offline", "source": str(self.source.resolve())}
        except (OSError, ValueError) as error:
            return {"status": "error", "network": "offline", "error": str(error)}
