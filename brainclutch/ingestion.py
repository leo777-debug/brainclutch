from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from .connectors import BrainclutchConnector
from .database import BrainclutchDatabase
from .local_connectors import (
    ChatGPTExportConnector,
    GenericAITranscriptConnector,
    LocalFileConnector,
    ObsidianConnector,
)
from .local_connectors.common import content_hash, read_source_bytes
from .paths import BrainclutchPaths


@dataclass(frozen=True, slots=True)
class ImportSummary:
    connector_id: str
    files_read: int
    records_created: int
    records_skipped: int
    observations_created: int
    source_files_unchanged: bool


def detect_connector(path: Path, requested: str = "auto") -> BrainclutchConnector:
    source = Path(path)
    choices = {
        "files": LocalFileConnector,
        "obsidian": ObsidianConnector,
        "chatgpt": ChatGPTExportConnector,
        "transcript": GenericAITranscriptConnector,
    }
    if requested != "auto":
        try:
            return choices[requested](source)
        except KeyError as error:
            raise ValueError(f"unknown connector: {requested}") from error

    resolved = source.resolve(strict=True)
    if resolved.is_dir():
        if (resolved / ".obsidian").is_dir():
            return ObsidianConnector(source)
        if (resolved / "conversations.json").is_file():
            return ChatGPTExportConnector(source)
        return LocalFileConnector(source)
    if resolved.suffix.lower() in {".md", ".markdown", ".txt"}:
        return LocalFileConnector(source)
    if resolved.name.lower() == "conversations.json":
        raw = read_source_bytes(resolved)
        try:
            payload = json.loads(raw.decode("utf-8-sig"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            payload = None
        conversations = payload if isinstance(payload, list) else payload.get("conversations") if isinstance(payload, dict) else []
        if isinstance(conversations, list) and any(
            isinstance(item, dict) and isinstance(item.get("mapping"), dict)
            for item in conversations
        ):
            return ChatGPTExportConnector(source)
    if resolved.suffix.lower() == ".json":
        raw = read_source_bytes(resolved)
        try:
            payload = json.loads(raw.decode("utf-8-sig"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            payload = None
        candidates = []
        if isinstance(payload, dict):
            candidates = [payload]
            for key in ("conversations", "chats", "transcripts"):
                if isinstance(payload.get(key), list):
                    candidates.extend(item for item in payload[key] if isinstance(item, dict))
        elif isinstance(payload, list):
            candidates = [item for item in payload if isinstance(item, dict)]
        if any(isinstance(item.get("messages") or item.get("chat_messages"), list) for item in candidates):
            return GenericAITranscriptConnector(source)
    return LocalFileConnector(source)


class IngestionService:
    def __init__(self, database: BrainclutchDatabase, paths: BrainclutchPaths):
        self.database = database
        self.paths = paths

    def _write_evidence(self, connector_id: str, digest: str, extension: str, payload: bytes) -> Path:
        if not re.fullmatch(r"[a-z0-9-]+", connector_id):
            raise ValueError("invalid connector id")
        suffix = extension.lower() if re.fullmatch(r"\.[a-z0-9]+", extension.lower()) else ".bin"
        if content_hash(payload) != digest:
            raise ValueError("connector evidence hash does not match its payload")
        directory = (self.paths.evidence / connector_id).resolve()
        directory.mkdir(parents=True, exist_ok=True)
        destination = directory / f"{digest}{suffix}"
        try:
            with destination.open("xb") as evidence_file:
                evidence_file.write(payload)
        except FileExistsError:
            if content_hash(destination.read_bytes()) != digest:
                raise RuntimeError("existing evidence snapshot failed its integrity check")
        return destination

    async def ingest(self, connector: BrainclutchConnector) -> ImportSummary:
        await connector.validate()
        if connector.manifest.network_required or connector.manifest.network:
            raise PermissionError("Phase 2 ingestion accepts offline connectors only")
        self.database.register_connector(connector.manifest)
        run_id = self.database.start_connector_run(connector.manifest.id)
        files_read = records_created = records_skipped = observations_created = 0
        before_hashes: dict[Path, str] = {}
        try:
            sources = [
                source
                async for source in connector.enumerate()
                if self.paths.root != source.resolve()
                and self.paths.root not in source.resolve().parents
            ]
            for source in sources:
                before_hashes[source] = content_hash(read_source_bytes(source))
            for source in sources:
                files_read += 1
                records = await connector.read(source)
                for record in records:
                    evidence = self._write_evidence(
                        record.connector_id,
                        record.content_hash,
                        record.evidence_extension,
                        record.evidence_bytes,
                    )
                    _, created, observation_count = self.database.store_imported_record(record, evidence)
                    records_created += int(created)
                    records_skipped += int(not created)
                    observations_created += observation_count
            unchanged = all(content_hash(read_source_bytes(source)) == original for source, original in before_hashes.items())
            if not unchanged:
                raise RuntimeError("a source file changed during ingestion")
            self.database.finish_connector_run(run_id, status="succeeded", records_created=records_created)
            return ImportSummary(
                connector_id=connector.manifest.id,
                files_read=files_read,
                records_created=records_created,
                records_skipped=records_skipped,
                observations_created=observations_created,
                source_files_unchanged=True,
            )
        except Exception as error:
            self.database.finish_connector_run(
                run_id,
                status="failed",
                records_created=records_created,
                error=f"{type(error).__name__}: {error}",
            )
            raise
