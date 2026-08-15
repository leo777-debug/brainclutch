from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any


def utc_now() -> str:
    return datetime.now(UTC).isoformat()


class OwnerScope(StrEnum):
    PRIVATE = "private"
    PUBLIC = "public"
    ALGORITHMIC = "algorithmic"


class ClaimStatus(StrEnum):
    OBSERVED = "observed"
    INFERRED = "inferred"
    USER_CONFIRMED = "user_confirmed"
    CONTRADICTED = "contradicted"
    UNKNOWN = "unknown"


class NoteState(StrEnum):
    ACTIVE = "active"
    PAUSED = "paused"
    COMPLETED = "completed"
    ABANDONED = "abandoned"


class SignalStatus(StrEnum):
    INFERRED = "inferred"
    USER_CONFIRMED = "user_confirmed"
    CONTRADICTED = "contradicted"
    SUPERSEDED = "superseded"


@dataclass(frozen=True, slots=True)
class SourceRecordInput:
    connector_id: str
    source_type: str
    source_uri: str
    external_id: str | None = None
    original_timestamp: str | None = None
    content_hash: str = ""
    raw_metadata: dict[str, Any] = field(default_factory=dict)
    local_evidence_path: str | None = None
    owner_scope: OwnerScope = OwnerScope.PRIVATE
    permission_scope: str = "read_only"
    network_origin: bool = False
    collected_at: str = field(default_factory=utc_now)


@dataclass(frozen=True, slots=True)
class ObservationInput:
    source_record_id: str
    text: str
    timestamp: str | None = None
    structured_metadata: dict[str, Any] = field(default_factory=dict)
    entity_mentions: list[str] = field(default_factory=list)
    importance: float = 0.5
    session_id: str | None = None
    claim_status: ClaimStatus = ClaimStatus.OBSERVED
    created_at: str = field(default_factory=utc_now)


@dataclass(frozen=True, slots=True)
class EntityInput:
    type: str
    canonical_name: str
    aliases: list[str] = field(default_factory=list)
    properties: dict[str, Any] = field(default_factory=dict)
    confidence: float = 1.0
    claim_status: ClaimStatus = ClaimStatus.OBSERVED
    created_at: str = field(default_factory=utc_now)


@dataclass(frozen=True, slots=True)
class EpisodeInput:
    title: str
    summary: str
    source_record_id: str
    timestamp: str | None = None
    session_id: str | None = None
    confidence: float = 1.0
    metadata: dict[str, Any] = field(default_factory=dict)
    claim_status: ClaimStatus = ClaimStatus.OBSERVED
    created_at: str = field(default_factory=utc_now)


@dataclass(frozen=True, slots=True)
class SignalInput:
    type: str
    statement: str
    confidence: float
    first_observed: str
    last_observed: str
    supporting_observation_ids: list[str]
    inference_method: str
    status: SignalStatus = SignalStatus.INFERRED
    created_at: str = field(default_factory=utc_now)


@dataclass(frozen=True, slots=True)
class NoteInput:
    type: str
    title: str
    content: str = ""
    state: NoteState = NoteState.ACTIVE
    source_record_id: str | None = None
    created_at: str = field(default_factory=utc_now)


@dataclass(frozen=True, slots=True)
class EdgeInput:
    from_entity_id: str
    relationship: str
    to_entity_id: str
    confidence: float = 1.0
    claim_status: ClaimStatus = ClaimStatus.OBSERVED
    properties: dict[str, Any] = field(default_factory=dict)
    created_at: str = field(default_factory=utc_now)


@dataclass(frozen=True, slots=True)
class ImportedObservation:
    text: str
    timestamp: str | None = None
    structured_metadata: dict[str, Any] = field(default_factory=dict)
    entity_mentions: list[str] = field(default_factory=list)
    importance: float = 0.5


@dataclass(frozen=True, slots=True)
class ImportedRecord:
    connector_id: str
    source_type: str
    source_uri: str
    title: str
    summary: str
    content_hash: str
    evidence_bytes: bytes
    evidence_extension: str
    observations: tuple[ImportedObservation, ...]
    external_id: str | None = None
    original_timestamp: str | None = None
    session_id: str | None = None
    raw_metadata: dict[str, Any] = field(default_factory=dict)
    owner_scope: OwnerScope = OwnerScope.PRIVATE
    network_origin: bool = False
