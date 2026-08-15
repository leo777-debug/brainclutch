from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from .database import BrainclutchDatabase

CATEGORIES = (
    "current_projects",
    "important_people",
    "organizations",
    "topics",
    "recurring_interests",
    "accounts",
    "domains",
    "recent_focus",
    "active_notes",
    "recent_changes",
    "unresolved_questions",
)

ENTITY_CATEGORIES = {
    "project": "current_projects",
    "repository": "current_projects",
    "person": "important_people",
    "organization": "organizations",
    "topic": "topics",
    "technology": "topics",
    "ai model": "topics",
    "username": "accounts",
    "email": "accounts",
    "account": "accounts",
    "service": "accounts",
    "domain": "domains",
    "website": "domains",
}


@dataclass(frozen=True, slots=True)
class ClutchIndexPolicy:
    max_per_category: int = 20
    max_evidence_per_entry: int = 200
    project_recency_days: int = 180
    focus_recency_days: int = 90
    recent_change_limit: int = 12


class ClutchIndexService:
    """Builds a non-authoritative, evidence-linked snapshot from local memory."""

    def __init__(self, database: BrainclutchDatabase, policy: ClutchIndexPolicy | None = None):
        self.database = database
        self.policy = policy or ClutchIndexPolicy()

    def refresh(self) -> dict[str, Any]:
        run_id = self.database.start_clutch_index_run()
        try:
            entries = self._derive_entries()
            counts = Counter(entry["category"] for entry in entries)
            self.database.complete_clutch_index_run(run_id, entries, dict(counts))
            return self.snapshot()
        except Exception as exc:
            self.database.fail_clutch_index_run(run_id, str(exc))
            raise

    def snapshot(self, *, category: str | None = None, owner_scope: str | None = None,
                 claim_status: str | None = None, limit: int = 200) -> dict[str, Any]:
        if category is not None and category not in CATEGORIES:
            raise ValueError("unknown Clutch Index category")
        if owner_scope is not None and owner_scope not in {"private", "public", "algorithmic"}:
            raise ValueError("invalid owner scope")
        if claim_status is not None and claim_status not in {"observed", "inferred", "user_confirmed", "contradicted", "unknown"}:
            raise ValueError("invalid claim status")
        if not 1 <= limit <= 500:
            raise ValueError("limit must be between 1 and 500")
        data = self.database.clutch_index_snapshot(category=category, owner_scope=owner_scope, claim_status=claim_status, limit=limit)
        grouped = {item: [] for item in CATEGORIES}
        for entry in data["entries"]:
            grouped[entry["category"]].append(entry)
        data["categories"] = grouped
        data["category_order"] = list(CATEGORIES)
        data["entry_count"] = len(data["entries"])
        return data

    def evidence(self, entry_id: str) -> dict[str, Any] | None:
        return self.database.clutch_index_evidence(entry_id)

    def _derive_entries(self) -> list[dict[str, Any]]:
        now = datetime.now(UTC)
        project_cutoff = (now - timedelta(days=self.policy.project_recency_days)).isoformat()
        focus_cutoff = (now - timedelta(days=self.policy.focus_recency_days)).isoformat()
        buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)

        for row in self.database.clutch_entity_candidates():
            entity_type = row["type"].strip().lower()
            category = ENTITY_CATEGORIES.get(entity_type)
            if category is None:
                continue
            if category == "current_projects" and row["last_observed"] < project_cutoff:
                continue
            evidence = row["evidence_ids"][: self.policy.max_evidence_per_entry]
            metadata = {
                "entity_type": row["type"],
                "evidence_count": row["evidence_count"],
                "first_observed": row["first_observed"],
                "last_observed": row["last_observed"],
                "owner_scopes": row["owner_scopes"],
            }
            buckets[category].append(self._entry(
                category, row["canonical_name"],
                f"{row['type']} supported by {row['evidence_count']} observation{'s' if row['evidence_count'] != 1 else ''}.",
                row["confidence"], row["claim_status"], evidence, "entity", row["id"], metadata,
            ))
            if entity_type in {"project", "repository", "topic", "technology", "ai model"} and row["last_observed"] >= focus_cutoff:
                focus_confidence = min(0.95, 0.5 + 0.05 * row["evidence_count"])
                buckets["recent_focus"].append(self._entry(
                    "recent_focus", row["canonical_name"],
                    f"Recent evidence repeatedly references this {row['type'].lower()}.",
                    focus_confidence, "inferred", evidence, "entity", row["id"], metadata,
                ))

        for row in self.database.clutch_signal_candidates():
            evidence = row["evidence_ids"][: self.policy.max_evidence_per_entry]
            buckets["recurring_interests"].append(self._entry(
                "recurring_interests", row["statement"],
                f"Inferred from {row['evidence_count']} observations between {row['first_observed']} and {row['last_observed']}.",
                row["confidence"], "user_confirmed" if row["status"] == "user_confirmed" else "inferred",
                evidence, "signal", row["id"], {
                    "signal_type": row["type"], "signal_status": row["status"],
                    "evidence_count": row["evidence_count"], "first_observed": row["first_observed"],
                    "last_observed": row["last_observed"], "owner_scopes": row["owner_scopes"],
                    "inference_method": row["inference_method"],
                },
            ))

        for row in self.database.clutch_note_candidates():
            evidence = row["evidence_ids"][: self.policy.max_evidence_per_entry]
            if not evidence:
                continue
            metadata = {"note_type": row["type"], "state": row["state"], "owner_scopes": row["owner_scopes"], "evidence_count": len(evidence)}
            buckets["active_notes"].append(self._entry(
                "active_notes", row["title"], row["content"] or f"Active {row['type'].lower()} note.",
                1.0, "observed", evidence, "note", row["id"], metadata,
            ))
            if row["type"].strip().lower() == "question":
                buckets["unresolved_questions"].append(self._entry(
                    "unresolved_questions", row["title"], row["content"] or "This question remains active.",
                    1.0, "observed", evidence, "note", row["id"], metadata,
                ))

        for row in self.database.clutch_recent_episodes(self.policy.recent_change_limit):
            evidence = row["evidence_ids"][: self.policy.max_evidence_per_entry]
            if not evidence:
                continue
            buckets["recent_changes"].append(self._entry(
                "recent_changes", row["title"], row["summary"], row["confidence"], row["claim_status"],
                evidence, "episode", row["id"], {
                    "timestamp": row["timestamp"], "session_id": row["session_id"],
                    "connector_id": row["connector_id"], "source_type": row["record_source_type"],
                    "owner_scopes": [row["owner_scope"]], "evidence_count": len(evidence),
                },
            ))

        entries: list[dict[str, Any]] = []
        for category in CATEGORIES:
            ranked = sorted(
                buckets[category],
                key=lambda item: (-item["confidence"], -item["metadata"].get("evidence_count", 0), item["label"].casefold()),
            )[: self.policy.max_per_category]
            for rank, item in enumerate(ranked, start=1):
                item["rank"] = rank
                entries.append(item)
        return entries

    @staticmethod
    def _entry(category: str, label: str, summary: str, confidence: float, claim_status: str,
               evidence_ids: list[str], source_type: str, source_id: str, metadata: dict[str, Any]) -> dict[str, Any]:
        return {
            "category": category,
            "label": label.strip(),
            "summary": summary.strip(),
            "confidence": float(confidence),
            "claim_status": claim_status,
            "evidence_ids": list(dict.fromkeys(evidence_ids)),
            "source_type": source_type,
            "source_id": source_id,
            "metadata": metadata,
            "rank": 0,
        }
