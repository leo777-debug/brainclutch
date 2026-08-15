from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class BrainclutchPaths:
    root: Path
    database: Path
    evidence: Path
    cache: Path
    indexes: Path
    models: Path
    plugins: Path
    logs: Path
    config: Path

    @classmethod
    def from_root(cls, root: Path) -> "BrainclutchPaths":
        root = root.expanduser().resolve()
        return cls(
            root=root,
            database=root / "brainclutch.db",
            evidence=root / "evidence",
            cache=root / "cache",
            indexes=root / "indexes",
            models=root / "models",
            plugins=root / "plugins",
            logs=root / "logs",
            config=root / "config",
        )

    def ensure(self) -> "BrainclutchPaths":
        for directory in (
            self.root,
            self.evidence,
            self.cache,
            self.indexes,
            self.models,
            self.plugins,
            self.logs,
            self.config,
        ):
            directory.mkdir(parents=True, exist_ok=True)
        return self


def default_data_dir() -> Path:
    override = os.environ.get("BRAINCLUTCH_HOME")
    return Path(override) if override else Path.home() / ".brainclutch"
