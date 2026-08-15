from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from ..connectors import BrainclutchConnector, ConnectorManifest
from ..models import ImportedObservation, ImportedRecord
from .common import content_hash, decode_text, iter_regular_files, read_source_bytes, to_timestamp

LOCAL_EXTENSIONS = frozenset({".txt", ".md", ".markdown", ".json"})
WIKILINK = re.compile(r"\[\[([^\]|#]+)(?:[|#][^\]]*)?\]\]")


class LocalFileConnector(BrainclutchConnector):
    manifest = ConnectorManifest(
        id="local-files",
        name="Local Files",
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
            raise ValueError("local source must be a regular file or directory")

    async def enumerate(self):
        for path in iter_regular_files(self.source, LOCAL_EXTENSIONS):
            yield path

    async def read(self, source: Path) -> tuple[ImportedRecord, ...]:
        raw = read_source_bytes(source)
        text = decode_text(raw)
        metadata: dict[str, Any] = {
            "filename": source.name,
            "extension": source.suffix.lower(),
            "size_bytes": len(raw),
        }
        if source.suffix.lower() == ".json":
            try:
                parsed = json.loads(text)
                text = json.dumps(parsed, ensure_ascii=False, indent=2)
                metadata["json_root_type"] = type(parsed).__name__
            except json.JSONDecodeError as error:
                metadata["json_parse_error"] = f"line {error.lineno}, column {error.colno}"
        mentions = sorted(set(WIKILINK.findall(text))) if source.suffix.lower() in {".md", ".markdown"} else []
        digest = content_hash(raw)
        record = ImportedRecord(
            connector_id=self.manifest.id,
            source_type="document",
            source_uri=source.resolve().as_uri(),
            title=source.stem,
            summary=f"Imported local {source.suffix.lower().lstrip('.').upper()} document",
            content_hash=digest,
            evidence_bytes=raw,
            evidence_extension=source.suffix.lower() or ".txt",
            observations=(ImportedObservation(text=text, entity_mentions=mentions),),
            external_id=str(source.resolve()),
            original_timestamp=to_timestamp(source.stat().st_mtime),
            session_id=f"document:{digest[:16]}",
            raw_metadata=metadata,
        )
        return (record,)

    async def health_check(self) -> dict[str, Any]:
        try:
            await self.validate()
            return {"status": "ok", "network": "offline", "source": str(self.source.resolve())}
        except (OSError, ValueError) as error:
            return {"status": "error", "network": "offline", "error": str(error)}


class ObsidianConnector(LocalFileConnector):
    manifest = ConnectorManifest(
        id="obsidian",
        name="Obsidian Vault",
        version="1.0.0",
        network_required=False,
        filesystem_read=True,
    )

    async def validate(self) -> None:
        if self.source.is_symlink():
            raise ValueError("symlink sources are not supported")
        resolved = self.source.resolve(strict=True)
        if not resolved.is_dir():
            raise ValueError("Obsidian source must be a vault directory")

    async def enumerate(self):
        for path in iter_regular_files(self.source, {".md", ".markdown"}, ignored_parts={".obsidian", ".trash"}):
            yield path

    async def read(self, source: Path) -> tuple[ImportedRecord, ...]:
        base = (await super().read(source))[0]
        relative = str(source.resolve().relative_to(self.source.resolve())).replace("\\", "/")
        return (
            ImportedRecord(
                connector_id=self.manifest.id,
                source_type="obsidian_note",
                source_uri=base.source_uri,
                title=base.title,
                summary="Imported read-only Obsidian note",
                content_hash=base.content_hash,
                evidence_bytes=base.evidence_bytes,
                evidence_extension=base.evidence_extension,
                observations=base.observations,
                external_id=relative,
                original_timestamp=base.original_timestamp,
                session_id=f"obsidian:{base.content_hash[:16]}",
                raw_metadata={**base.raw_metadata, "vault_relative_path": relative},
            ),
        )
