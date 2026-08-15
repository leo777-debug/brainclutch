from __future__ import annotations

from pathlib import Path
from typing import Any

from ..connectors import BrainclutchConnector, ConnectorManifest
from ..models import ImportedObservation, ImportedRecord
from .common import canonical_json_bytes, content_hash, message_text, read_source_bytes, to_timestamp


def _ordered_message_nodes(conversation: dict[str, Any]) -> list[dict[str, Any]]:
    mapping = conversation.get("mapping")
    if not isinstance(mapping, dict):
        return []
    ordered: list[dict[str, Any]] = []
    current = conversation.get("current_node")
    seen: set[str] = set()
    while isinstance(current, str) and current in mapping and current not in seen:
        seen.add(current)
        node = mapping[current]
        if isinstance(node, dict):
            ordered.append(node)
            current = node.get("parent")
        else:
            break
    ordered.reverse()
    if any(isinstance(node.get("message"), dict) for node in ordered):
        return ordered
    nodes = [node for node in mapping.values() if isinstance(node, dict)]
    return sorted(
        nodes,
        key=lambda node: (node.get("message") or {}).get("create_time") or 0,
    )


def _conversation_record(conversation: dict[str, Any], source: Path, index: int) -> ImportedRecord | None:
    conversation_id = str(conversation.get("id") or conversation.get("conversation_id") or f"conversation-{index}")
    title = str(conversation.get("title") or "Untitled ChatGPT conversation").strip()
    observations: list[ImportedObservation] = []
    for node in _ordered_message_nodes(conversation):
        message = node.get("message")
        if not isinstance(message, dict):
            continue
        content = message.get("content")
        text = message_text(content.get("parts") if isinstance(content, dict) else content)
        if not text:
            continue
        author = message.get("author") if isinstance(message.get("author"), dict) else {}
        role = str(author.get("role") or "unknown")
        metadata = message.get("metadata") if isinstance(message.get("metadata"), dict) else {}
        observations.append(
            ImportedObservation(
                text=text,
                timestamp=to_timestamp(message.get("create_time")),
                structured_metadata={
                    "role": role,
                    "message_id": message.get("id"),
                    "model_slug": metadata.get("model_slug"),
                    "content_type": content.get("content_type") if isinstance(content, dict) else None,
                },
            )
        )
    if not observations:
        return None
    evidence = canonical_json_bytes(conversation)
    created = to_timestamp(conversation.get("create_time")) or observations[0].timestamp
    metadata = {
        "export_file": source.name,
        "message_count": len(observations),
        "update_time": to_timestamp(conversation.get("update_time")),
        "conversation_template_id": conversation.get("conversation_template_id"),
        "gizmo_id": conversation.get("gizmo_id"),
        "workspace_id": conversation.get("workspace_id"),
    }
    return ImportedRecord(
        connector_id="chatgpt-export",
        source_type="ai_conversation",
        source_uri=f"{source.resolve().as_uri()}#conversation={conversation_id}",
        title=title,
        summary=f"ChatGPT conversation with {len(observations)} messages",
        content_hash=content_hash(evidence),
        evidence_bytes=evidence,
        evidence_extension=".json",
        observations=tuple(observations),
        external_id=conversation_id,
        original_timestamp=created,
        session_id=f"chatgpt:{conversation_id}",
        raw_metadata=metadata,
    )


class ChatGPTExportConnector(BrainclutchConnector):
    manifest = ConnectorManifest(
        id="chatgpt-export",
        name="ChatGPT Export",
        version="1.0.0",
        network_required=False,
        filesystem_read=True,
    )

    def __init__(self, source: Path):
        self.source = Path(source)

    def _export_file(self) -> Path:
        source = self.source.resolve(strict=True)
        return source / "conversations.json" if source.is_dir() else source

    async def validate(self) -> None:
        if self.source.is_symlink():
            raise ValueError("symlink sources are not supported")
        export_file = self._export_file()
        if not export_file.is_file() or export_file.suffix.lower() != ".json":
            raise ValueError("ChatGPT export must be conversations.json or its containing directory")

    async def enumerate(self):
        yield self._export_file()

    async def read(self, source: Path) -> tuple[ImportedRecord, ...]:
        raw = read_source_bytes(source)
        import json

        payload = json.loads(raw.decode("utf-8-sig"))
        conversations = payload if isinstance(payload, list) else payload.get("conversations") if isinstance(payload, dict) else None
        if not isinstance(conversations, list):
            raise ValueError("ChatGPT export does not contain a conversation list")
        records = [
            record
            for index, conversation in enumerate(conversations)
            if isinstance(conversation, dict)
            and (record := _conversation_record(conversation, source, index)) is not None
        ]
        return tuple(records)

    async def health_check(self) -> dict[str, Any]:
        try:
            await self.validate()
            return {"status": "ok", "network": "offline", "source": str(self._export_file())}
        except (OSError, ValueError) as error:
            return {"status": "error", "network": "offline", "error": str(error)}
