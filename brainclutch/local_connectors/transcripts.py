from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from ..connectors import BrainclutchConnector, ConnectorManifest
from ..models import ImportedObservation, ImportedRecord
from .common import canonical_json_bytes, content_hash, decode_text, message_text, read_source_bytes, to_timestamp

ROLE_LINE = re.compile(r"^(?:#{1,6}\s*)?(user|human|assistant|ai|system)\s*:\s*(.*)$", re.IGNORECASE)


def _text_messages(text: str) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = []
    role: str | None = None
    buffer: list[str] = []
    for line in text.splitlines():
        match = ROLE_LINE.match(line.strip())
        if match:
            if buffer and role:
                messages.append({"role": role, "content": "\n".join(buffer).strip()})
            role = match.group(1).lower()
            buffer = [match.group(2)]
        elif role:
            buffer.append(line)
    if buffer and role:
        messages.append({"role": role, "content": "\n".join(buffer).strip()})
    return [message for message in messages if message["content"]]


def _conversation_list(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, dict):
        for key in ("conversations", "chats", "transcripts"):
            if isinstance(payload.get(key), list):
                return [item for item in payload[key] if isinstance(item, dict)]
        if any(isinstance(payload.get(key), list) for key in ("messages", "chat_messages")):
            return [payload]
    if isinstance(payload, list):
        if all(isinstance(item, dict) and ("role" in item or "sender" in item) for item in payload):
            return [{"messages": payload}]
        return [item for item in payload if isinstance(item, dict)]
    return []


def _messages(conversation: dict[str, Any]) -> list[dict[str, Any]]:
    values = conversation.get("messages") or conversation.get("chat_messages") or []
    return [value for value in values if isinstance(value, dict)] if isinstance(values, list) else []


def _record(conversation: dict[str, Any], source: Path, index: int, *, evidence: bytes | None = None) -> ImportedRecord | None:
    external_id = str(conversation.get("id") or conversation.get("uuid") or f"transcript-{index}")
    title = str(conversation.get("title") or conversation.get("name") or source.stem).strip()
    observations: list[ImportedObservation] = []
    for message_index, message in enumerate(_messages(conversation)):
        sender = message.get("role") or message.get("sender") or message.get("author") or "unknown"
        if isinstance(sender, dict):
            sender = sender.get("role") or sender.get("name") or "unknown"
        text = message_text(message.get("content") or message.get("text") or message.get("message"))
        if not text:
            continue
        observations.append(
            ImportedObservation(
                text=text,
                timestamp=to_timestamp(message.get("timestamp") or message.get("created_at") or message.get("created_time")),
                structured_metadata={
                    "role": str(sender).lower(),
                    "message_id": message.get("id") or message.get("uuid") or str(message_index),
                    "model": message.get("model"),
                },
            )
        )
    if not observations:
        return None
    raw_evidence = evidence or canonical_json_bytes(conversation)
    return ImportedRecord(
        connector_id="generic-ai-transcript",
        source_type="ai_conversation",
        source_uri=f"{source.resolve().as_uri()}#conversation={external_id}",
        title=title,
        summary=f"AI transcript with {len(observations)} messages",
        content_hash=content_hash(raw_evidence),
        evidence_bytes=raw_evidence,
        evidence_extension=source.suffix.lower() or ".json",
        observations=tuple(observations),
        external_id=external_id,
        original_timestamp=to_timestamp(conversation.get("created_at") or conversation.get("created_time")) or observations[0].timestamp,
        session_id=f"transcript:{external_id}",
        raw_metadata={"export_file": source.name, "message_count": len(observations)},
    )


class GenericAITranscriptConnector(BrainclutchConnector):
    manifest = ConnectorManifest(
        id="generic-ai-transcript",
        name="Generic AI Transcript",
        version="1.0.0",
        network_required=False,
        filesystem_read=True,
    )

    def __init__(self, source: Path):
        self.source = Path(source)

    async def validate(self) -> None:
        if self.source.is_symlink():
            raise ValueError("symlink sources are not supported")
        source = self.source.resolve(strict=True)
        if not source.is_file() or source.suffix.lower() not in {".json", ".md", ".markdown", ".txt"}:
            raise ValueError("transcript must be a JSON, Markdown, or TXT file")

    async def enumerate(self):
        yield self.source.resolve(strict=True)

    async def read(self, source: Path) -> tuple[ImportedRecord, ...]:
        raw = read_source_bytes(source)
        if source.suffix.lower() == ".json":
            payload = json.loads(raw.decode("utf-8-sig"))
            conversations = _conversation_list(payload)
            records = [
                record
                for index, conversation in enumerate(conversations)
                if (record := _record(conversation, source, index)) is not None
            ]
            if not records:
                raise ValueError("JSON does not contain recognizable AI transcript messages")
            return tuple(records)

        text = decode_text(raw)
        messages = _text_messages(text)
        if not messages:
            messages = [{"role": "unknown", "content": text}]
        record = _record(
            {"id": content_hash(raw)[:16], "title": source.stem, "messages": messages},
            source,
            0,
            evidence=raw,
        )
        return (record,) if record else ()

    async def health_check(self) -> dict[str, Any]:
        try:
            await self.validate()
            return {"status": "ok", "network": "offline", "source": str(self.source.resolve())}
        except (OSError, ValueError) as error:
            return {"status": "error", "network": "offline", "error": str(error)}
