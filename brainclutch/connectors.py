from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .models import ImportedRecord


@dataclass(frozen=True, slots=True)
class ConnectorManifest:
    id: str
    name: str
    version: str
    network_required: bool
    filesystem_read: bool
    filesystem_write: bool = False
    network: bool = False
    external_modify: bool = False
    outputs: tuple[str, ...] = ("source_record", "observation", "episode")

    def __post_init__(self) -> None:
        if self.filesystem_write or self.external_modify:
            raise ValueError("source mutation permissions are forbidden")
        if self.network != self.network_required:
            raise ValueError("network permission must match the declared network requirement")


class BrainclutchConnector(ABC):
    """Read-only connector contract. Source mutation methods do not exist."""

    manifest: ConnectorManifest

    @abstractmethod
    async def validate(self) -> None:
        raise NotImplementedError

    @abstractmethod
    async def enumerate(self) -> AsyncIterator[Path]:
        raise NotImplementedError

    @abstractmethod
    async def read(self, source: Path) -> tuple[ImportedRecord, ...]:
        raise NotImplementedError

    @abstractmethod
    async def health_check(self) -> dict[str, Any]:
        raise NotImplementedError
