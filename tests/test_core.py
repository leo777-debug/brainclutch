from __future__ import annotations

import hashlib
import json
import socket
import sqlite3
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

from brainclutch.database import BrainclutchDatabase
from brainclutch.models import (
    ClaimStatus,
    EdgeInput,
    EntityInput,
    EpisodeInput,
    ObservationInput,
    SignalInput,
    SourceRecordInput,
)
from brainclutch.paths import BrainclutchPaths
from brainclutch.reasoning import LocalSignalReasoner
from brainclutch.server import create_server


class CoreTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.paths = BrainclutchPaths.from_root(self.root / "data").ensure()
        self.database = BrainclutchDatabase(self.paths.database)
        self.database.migrate()

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def seed_observation(self, *, text: str = "Brainclutch stores evidence locally") -> tuple[str, str]:
        source_id = self.database.add_source_record(
            SourceRecordInput(
                connector_id="brainclutch-core",
                source_type="test",
                source_uri="test://fixture",
                content_hash=hashlib.sha256(text.encode()).hexdigest(),
            )
        )
        observation_id = self.database.add_observation(
            ObservationInput(source_record_id=source_id, text=text, session_id="session-a")
        )
        return source_id, observation_id


class SchemaTests(CoreTestCase):
    def test_required_phase_one_and_audit_tables_exist(self) -> None:
        required = {
            "source_records", "observations", "episodes", "signals", "notes", "entities",
            "edges", "edge_evidence", "connectors", "connector_runs", "plugins", "plugin_runs",
            "agent_runs", "agent_steps", "clutch_index_entries", "settings", "network_events",
            "search_documents", "search_documents_fts", "signal_evolution",
        }
        with self.database.connect(readonly=True) as connection:
            tables = {
                row[0]
                for row in connection.execute("SELECT name FROM sqlite_schema WHERE type IN ('table', 'view')")
            }
        self.assertTrue(required <= tables)

    def test_private_defaults_are_locked_down(self) -> None:
        privacy = self.database.privacy_snapshot()
        self.assertEqual("offline", privacy["network_mode"])
        self.assertEqual("none", privacy["brainclutch_cloud"])
        self.assertFalse(privacy["telemetry"])
        self.assertEqual("disabled", privacy["source_write_capability"])
        self.assertEqual(0, privacy["network_collectors_enabled"])

    def test_migrations_are_idempotent(self) -> None:
        with self.database.connect(readonly=True) as connection:
            before = connection.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0]
        self.database.migrate()
        self.database.migrate()
        with self.database.connect(readonly=True) as connection:
            count = connection.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0]
        self.assertEqual(before, count)


class ImmutabilityTests(CoreTestCase):
    def test_source_record_cannot_be_updated_or_deleted(self) -> None:
        source_id, _ = self.seed_observation()
        with self.assertRaisesRegex(sqlite3.IntegrityError, "immutable"):
            with self.database.connect() as connection:
                connection.execute("UPDATE source_records SET source_uri = 'changed' WHERE id = ?", (source_id,))
        with self.assertRaisesRegex(sqlite3.IntegrityError, "immutable"):
            with self.database.connect() as connection:
                connection.execute("DELETE FROM source_records WHERE id = ?", (source_id,))

    def test_observations_and_episodes_are_append_only(self) -> None:
        source_id, observation_id = self.seed_observation()
        episode_id = self.database.add_episode(
            EpisodeInput(title="Local milestone", summary="Phase 1", source_record_id=source_id, session_id="a")
        )
        for table, row_id in (("observations", observation_id), ("episodes", episode_id)):
            with self.assertRaisesRegex(sqlite3.IntegrityError, "append-only"):
                with self.database.connect() as connection:
                    connection.execute(f"DELETE FROM {table} WHERE id = ?", (row_id,))

    def test_indexing_core_records_does_not_change_source_files(self) -> None:
        source = self.root / "source.txt"
        source.write_text("This source must remain byte-for-byte identical.", encoding="utf-8")
        before = hashlib.sha256(source.read_bytes()).hexdigest()
        self.database.add_source_record(
            SourceRecordInput(
                connector_id="brainclutch-core",
                source_type="text",
                source_uri=source.as_uri(),
                content_hash=before,
                local_evidence_path=str(source),
            )
        )
        after = hashlib.sha256(source.read_bytes()).hexdigest()
        self.assertEqual(before, after)


class ProvenanceTests(CoreTestCase):
    def test_entities_edges_and_signals_require_evidence(self) -> None:
        _, observation_id = self.seed_observation()
        first = self.database.add_entity(EntityInput(type="Project", canonical_name="Brainclutch"), [observation_id])
        second = self.database.add_entity(EntityInput(type="Topic", canonical_name="Local AI"), [observation_id])
        self.database.add_edge(
            EdgeInput(from_entity_id=first, relationship="RELATES_TO", to_entity_id=second),
            [observation_id],
        )
        signal_id = self.database.add_signal(
            SignalInput(
                type="recurring_interest",
                statement="Local AI appears in the evidence.",
                confidence=0.7,
                first_observed="2026-08-13T00:00:00+00:00",
                last_observed="2026-08-13T00:00:00+00:00",
                supporting_observation_ids=[observation_id],
                inference_method="repeated-evidence-test",
            )
        )
        self.assertTrue(signal_id.startswith("sig_"))
        with self.assertRaises(ValueError):
            self.database.add_entity(EntityInput(type="Person", canonical_name="Unsupported"), [])
        with self.assertRaises(ValueError):
            self.database.add_signal(
                SignalInput(
                    type="unsupported",
                    statement="Unsupported inference",
                    confidence=0.2,
                    first_observed="2026-08-13T00:00:00+00:00",
                    last_observed="2026-08-13T00:00:00+00:00",
                    supporting_observation_ids=[],
                    inference_method="none",
                )
            )

    def test_similar_entities_are_not_silently_merged(self) -> None:
        _, observation_id = self.seed_observation()
        first = self.database.add_entity(EntityInput(type="Person", canonical_name="Alex"), [observation_id])
        second = self.database.add_entity(EntityInput(type="Person", canonical_name="Alex"), [observation_id])
        self.assertNotEqual(first, second)

    def test_observed_and_inferred_remain_distinct(self) -> None:
        _, observation_id = self.seed_observation()
        observed = self.database.add_entity(EntityInput(type="Topic", canonical_name="SQLite"), [observation_id])
        inferred = self.database.add_entity(
            EntityInput(type="Topic", canonical_name="Databases", claim_status=ClaimStatus.INFERRED, confidence=0.55),
            [observation_id],
        )
        with self.database.connect(readonly=True) as connection:
            states = {
                row["id"]: row["claim_status"]
                for row in connection.execute("SELECT id, claim_status FROM entities WHERE id IN (?, ?)", (observed, inferred))
            }
        self.assertEqual("observed", states[observed])
        self.assertEqual("inferred", states[inferred])


class SearchTests(CoreTestCase):
    def test_fts5_search_returns_local_observation(self) -> None:
        self.seed_observation(text="Local memory protects private evidence")
        results = self.database.search_observations("private")
        self.assertEqual(1, len(results))
        self.assertIn("private evidence", results[0]["text"])


class LocalReasoningTests(CoreTestCase):
    def test_one_off_mention_remains_an_observation(self) -> None:
        self.seed_observation(text="I tried Rust once yesterday")
        self.assertIsNone(LocalSignalReasoner(self.database).infer_recurring_interest("Rust"))
        self.assertEqual(0, self.database.stats()["signals"])

    def test_repeated_cross_session_evidence_creates_provenanced_signal(self) -> None:
        for index in range(5):
            source_id = self.database.add_source_record(
                SourceRecordInput(
                    connector_id="brainclutch-core",
                    source_type="test",
                    source_uri=f"test://reasoning/{index}",
                    content_hash=hashlib.sha256(f"evidence-{index}".encode()).hexdigest(),
                )
            )
            self.database.add_observation(
                ObservationInput(
                    source_record_id=source_id,
                    text=f"Local AI project evidence number {index}",
                    session_id=f"session-{index}",
                )
            )
        signal_id = LocalSignalReasoner(self.database).infer_recurring_interest("Local AI")
        self.assertIsNotNone(signal_id)
        with self.database.connect(readonly=True) as connection:
            signal = connection.execute(
                "SELECT status, evidence_count, supporting_observation_ids, inference_method FROM signals WHERE id = ?",
                (signal_id,),
            ).fetchone()
        self.assertEqual("inferred", signal["status"])
        self.assertEqual(5, signal["evidence_count"])
        self.assertEqual(5, len(json.loads(signal["supporting_observation_ids"])))
        self.assertEqual("local_frequency_v1", signal["inference_method"])

    def test_signal_evolution_preserves_both_histories_and_selects_the_successor(self) -> None:
        _, observation_id = self.seed_observation(text="Python and Rust preference evidence")
        previous = self.database.add_signal(SignalInput(
            type="technology_preference",
            statement="Python is commonly preferred.",
            confidence=0.75,
            first_observed="2026-01-01T00:00:00+00:00",
            last_observed="2026-01-31T00:00:00+00:00",
            supporting_observation_ids=[observation_id],
            inference_method="test_evolution",
            created_at="2026-01-31T00:00:00+00:00",
        ))
        successor = self.database.add_signal(SignalInput(
            type="technology_preference",
            statement="Rust is preferred for systems projects.",
            confidence=0.82,
            first_observed="2026-08-01T00:00:00+00:00",
            last_observed="2026-08-15T00:00:00+00:00",
            supporting_observation_ids=[observation_id],
            inference_method="test_evolution",
            created_at="2026-08-15T00:00:00+00:00",
        ))
        evolution_id = self.database.add_signal_evolution(previous, successor)
        history = self.database.signal_evolution(previous)
        self.assertEqual(1, len(history))
        self.assertEqual((previous, "EVOLVED_TO", successor), (
            history[0]["from_signal_id"], history[0]["relationship"], history[0]["to_signal_id"],
        ))
        self.assertEqual(
            {successor},
            {item["id"] for item in self.database.clutch_signal_candidates()},
            "the current-world index should prefer a Signal's successor",
        )
        from brainclutch.search import LocalSearchEngine, SearchRequest
        historical = LocalSearchEngine(self.database).search(SearchRequest(
            query="preferred", memory_types=("signal",), limit=10,
        ))
        self.assertEqual({previous, successor}, {item["memory_id"] for item in historical.results})
        with self.assertRaisesRegex(ValueError, "predecessor and one successor"):
            self.database.add_signal_evolution(previous, successor)
        with self.assertRaisesRegex(sqlite3.IntegrityError, "immutable"):
            with self.database.connect() as connection:
                connection.execute("UPDATE signals SET confidence=0.1 WHERE id=?", (previous,))
        with self.assertRaisesRegex(sqlite3.IntegrityError, "append-only"):
            with self.database.connect() as connection:
                connection.execute("DELETE FROM signal_evolution WHERE id=?", (evolution_id,))
        with self.database.connect(readonly=True) as connection:
            plan = connection.execute(
                "EXPLAIN QUERY PLAN SELECT to_signal_id FROM signal_evolution WHERE from_signal_id=?",
                (previous,),
            ).fetchall()
        self.assertIn("idx_signal_evolution_from", " ".join(row["detail"] for row in plan))

    def test_signal_evolution_database_guards_chronology_and_cycles(self) -> None:
        _, observation_id = self.seed_observation(text="Signal lineage guard evidence")

        def signal(statement: str, created_at: str) -> str:
            return self.database.add_signal(SignalInput(
                type="lineage_guard",
                statement=statement,
                confidence=0.7,
                first_observed=created_at,
                last_observed=created_at,
                supporting_observation_ids=[observation_id],
                inference_method="test_lineage_guard",
                created_at=created_at,
            ))

        earlier = signal("Earlier Signal", "2026-01-01T00:00:00+00:00")
        later = signal("Later Signal", "2026-02-01T00:00:00+00:00")
        with self.assertRaisesRegex(sqlite3.IntegrityError, "predate"):
            with self.database.connect() as connection:
                connection.execute(
                    "INSERT INTO signal_evolution(id, from_signal_id, to_signal_id, created_at) VALUES ('bad-time', ?, ?, ?)",
                    (later, earlier, "2026-03-01T00:00:00+00:00"),
                )

        timestamp = "2026-04-01T00:00:00+00:00"
        first = signal("Cycle Signal A", timestamp)
        second = signal("Cycle Signal B", timestamp)
        third = signal("Cycle Signal C", timestamp)
        self.database.add_signal_evolution(first, second)
        self.database.add_signal_evolution(second, third)
        with self.assertRaisesRegex(sqlite3.IntegrityError, "cycle"):
            with self.database.connect() as connection:
                connection.execute(
                    "INSERT INTO signal_evolution(id, from_signal_id, to_signal_id, created_at) VALUES ('bad-cycle', ?, ?, ?)",
                    (third, first, timestamp),
                )


class ServerTests(CoreTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.server = create_server(self.database, port=0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        super().tearDown()

    def test_non_loopback_binding_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "loopback"):
            create_server(self.database, host="0.0.0.0", port=0)

    def test_health_and_dashboard_are_available_offline(self) -> None:
        outbound: list[tuple[str, int]] = []
        original_create_connection = socket.create_connection

        def guarded_connection(address: tuple[str, int], *args: object, **kwargs: object):
            if address[0] not in {"127.0.0.1", "localhost", "::1"}:
                outbound.append(address)
            return original_create_connection(address, *args, **kwargs)

        with patch("socket.create_connection", guarded_connection):
            with urllib.request.urlopen(f"{self.base_url}/api/v1/health", timeout=2) as response:
                payload = json.load(response)
            with urllib.request.urlopen(self.base_url, timeout=2) as response:
                html = response.read().decode()
        self.assertTrue(payload["local_only"])
        self.assertIn("Your digital memory", html)
        self.assertNotIn("https://", html)
        self.assertEqual([], outbound)

    def test_api_exposes_no_mutation_methods(self) -> None:
        request = urllib.request.Request(f"{self.base_url}/api/v1/overview", data=b"{}", method="POST")
        with self.assertRaises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(request, timeout=2)
        self.assertEqual(405, error.exception.code)
        error.exception.close()


if __name__ == "__main__":
    unittest.main()
