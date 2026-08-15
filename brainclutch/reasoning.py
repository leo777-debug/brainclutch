from __future__ import annotations

from dataclasses import dataclass

from .database import BrainclutchDatabase
from .models import SignalInput


@dataclass(frozen=True, slots=True)
class InferencePolicy:
    min_evidence: int = 5
    min_sessions: int = 3
    max_evidence: int = 200


class LocalSignalReasoner:
    """Small deterministic inference pass for Phase 1 milestone verification.

    This is deliberately not an LLM. It promotes a caller-selected recurring
    topic only when repeated observations and distinct sessions satisfy the
    policy, and it retains complete provenance.
    """

    def __init__(self, database: BrainclutchDatabase, policy: InferencePolicy | None = None):
        self.database = database
        self.policy = policy or InferencePolicy()

    @staticmethod
    def _phrase_query(topic: str) -> str:
        normalized = " ".join(topic.split()).strip()
        if not normalized:
            raise ValueError("topic must not be empty")
        return f'"{normalized.replace(chr(34), chr(34) * 2)}"'

    def infer_recurring_interest(self, topic: str) -> str | None:
        observations = self.database.search_observations(
            self._phrase_query(topic),
            limit=self.policy.max_evidence,
        )
        session_keys = {
            row["session_id"] or f"source:{row['source_record_id']}"
            for row in observations
        }
        if len(observations) < self.policy.min_evidence or len(session_keys) < self.policy.min_sessions:
            return None

        chronology = sorted(row["timestamp"] or row["created_at"] for row in observations)
        confidence = min(0.95, 0.55 + 0.04 * len(observations) + 0.03 * len(session_keys))
        return self.database.add_signal(
            SignalInput(
                type="recurring_interest",
                statement=f"{topic} appears to be a recurring interest.",
                confidence=confidence,
                first_observed=chronology[0],
                last_observed=chronology[-1],
                supporting_observation_ids=[row["id"] for row in observations],
                inference_method="local_frequency_v1",
            )
        )
