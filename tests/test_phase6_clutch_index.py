from __future__ import annotations

import hashlib
import json
import sqlite3
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from brainclutch.clutch_index import CATEGORIES, ClutchIndexService
from brainclutch.database import BrainclutchDatabase
from brainclutch.models import (
    ClaimStatus,
    EntityInput,
    EpisodeInput,
    NoteInput,
    OwnerScope,
    SignalInput,
    SourceRecordInput,
    ObservationInput,
)
from brainclutch.paths import BrainclutchPaths
from brainclutch.server import create_server


class ClutchIndexTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.paths = BrainclutchPaths.from_root(Path(self.temp.name) / "data").ensure()
        self.database = BrainclutchDatabase(self.paths.database)
        self.database.migrate()

    def tearDown(self) -> None:
        self.temp.cleanup()

    def source_with_observations(self, name: str, count: int = 1, *, scope: OwnerScope = OwnerScope.PRIVATE,
                                 sessions: tuple[str, ...] = ("session-a",)) -> tuple[str, list[str]]:
        source = self.database.add_source_record(SourceRecordInput(
            connector_id="brainclutch-core",
            source_type="test",
            source_uri=f"test://index/{name}",
            content_hash=hashlib.sha256(name.encode()).hexdigest(),
            owner_scope=scope,
        ))
        observations = []
        for index in range(count):
            observations.append(self.database.add_observation(ObservationInput(
                source_record_id=source,
                text=f"{name} evidence {index}",
                timestamp=f"2026-08-{index + 1:02d}T12:00:00+00:00",
                session_id=sessions[index % len(sessions)],
            )))
        return source, observations

    def seed_world(self) -> dict[str, object]:
        project_source, project_evidence = self.source_with_observations("project", 3, sessions=("a", "b", "c"))
        person_source, person_evidence = self.source_with_observations("person", 2, scope=OwnerScope.PUBLIC)
        question_source, question_evidence = self.source_with_observations("question", 1)
        _, signal_evidence = self.source_with_observations("signal", 5, sessions=("a", "b", "c"))
        project = self.database.add_entity(EntityInput(type="Project", canonical_name="Brainclutch", confidence=0.9), project_evidence)
        person = self.database.add_entity(EntityInput(type="Person", canonical_name="Ada", confidence=0.8), person_evidence)
        contradicted = self.database.add_entity(EntityInput(type="Topic", canonical_name="Unsupported", confidence=0.9, claim_status=ClaimStatus.CONTRADICTED), project_evidence)
        signal = self.database.add_signal(SignalInput(
            type="recurring_interest",
            statement="Local-first software is a recurring interest.",
            confidence=0.86,
            first_observed="2026-08-01T12:00:00+00:00",
            last_observed="2026-08-05T12:00:00+00:00",
            supporting_observation_ids=signal_evidence,
            inference_method="test_thresholded_signal",
        ))
        note = self.database.add_note(NoteInput(
            type="Question", title="How should memory evolve?", content="Compare index generations.",
            source_record_id=question_source,
        ))
        unproven_note = self.database.add_note(NoteInput(type="Question", title="No evidence", content="Must stay out."))
        episode = self.database.add_episode(EpisodeInput(
            title="Phase 6 approved", summary="Clutch Index work began.", source_record_id=project_source,
            timestamp="2026-08-14T12:00:00+00:00", session_id="a",
        ))
        return {
            "project": project, "person": person, "contradicted": contradicted, "signal": signal,
            "note": note, "unproven_note": unproven_note, "episode": episode,
            "project_evidence": project_evidence, "person_evidence": person_evidence,
        }


class ClutchIndexGenerationTests(ClutchIndexTestCase):
    def test_refresh_builds_world_model_with_provenance(self) -> None:
        seeded = self.seed_world()
        result = ClutchIndexService(self.database).refresh()
        self.assertTrue(result["generated"])
        self.assertEqual(list(CATEGORIES), result["category_order"])
        self.assertIn("Brainclutch", [item["label"] for item in result["categories"]["current_projects"]])
        self.assertIn("Brainclutch", [item["label"] for item in result["categories"]["recent_focus"]])
        self.assertIn("Ada", [item["label"] for item in result["categories"]["important_people"]])
        self.assertIn("Local-first software is a recurring interest.", [item["label"] for item in result["categories"]["recurring_interests"]])
        self.assertIn("How should memory evolve?", [item["label"] for item in result["categories"]["unresolved_questions"]])
        self.assertIn("Phase 6 approved", [item["label"] for item in result["categories"]["recent_changes"]])
        all_entries = result["entries"]
        self.assertNotIn("Unsupported", [item["label"] for item in all_entries])
        self.assertNotIn("No evidence", [item["label"] for item in all_entries])
        self.assertTrue(all(item["evidence_observation_ids"] for item in all_entries))
        project_entry = next(item for item in result["categories"]["current_projects"] if item["source_id"] == seeded["project"])
        self.assertEqual(set(seeded["project_evidence"]), set(project_entry["evidence_observation_ids"]))

    def test_recent_episode_keeps_session_boundary(self) -> None:
        self.seed_world()
        result = ClutchIndexService(self.database).refresh()
        episode = next(item for item in result["categories"]["recent_changes"] if item["label"] == "Phase 6 approved")
        self.assertEqual(1, len(episode["evidence_observation_ids"]))

    def test_generations_are_preserved_and_entries_are_immutable(self) -> None:
        self.seed_world()
        service = ClutchIndexService(self.database)
        first = service.refresh()
        second = service.refresh()
        self.assertNotEqual(first["generation"]["id"], second["generation"]["id"])
        self.assertEqual(2, len(second["history"]))
        with self.database.connect(readonly=True) as connection:
            first_count = connection.execute("SELECT COUNT(*) FROM clutch_index_entries WHERE generation_id=?", (first["generation"]["id"],)).fetchone()[0]
        self.assertGreater(first_count, 0)
        entry_id = first["entries"][0]["id"]
        with self.assertRaisesRegex(sqlite3.IntegrityError, "immutable"):
            with self.database.connect() as connection:
                connection.execute("DELETE FROM clutch_index_entries WHERE id=?", (entry_id,))

    def test_scope_status_and_category_filters(self) -> None:
        self.seed_world()
        service = ClutchIndexService(self.database)
        service.refresh()
        public = service.snapshot(owner_scope="public")
        self.assertEqual(["Ada"], [item["label"] for item in public["entries"]])
        inferred = service.snapshot(claim_status="inferred")
        self.assertTrue(inferred["entries"])
        self.assertTrue(all(item["claim_status"] == "inferred" for item in inferred["entries"]))
        projects = service.snapshot(category="current_projects")
        self.assertTrue(projects["entries"])
        self.assertTrue(all(item["category"] == "current_projects" for item in projects["entries"]))
        with self.assertRaises(ValueError):
            service.snapshot(category="personality_profile")

    def test_evidence_explains_entry_and_uses_generation_index(self) -> None:
        self.seed_world()
        service = ClutchIndexService(self.database)
        result = service.refresh()
        entry = result["categories"]["important_people"][0]
        evidence = service.evidence(entry["id"])
        self.assertEqual("Ada", evidence["label"])
        self.assertEqual(2, len(evidence["evidence"]))
        self.assertTrue(all(item["owner_scope"] == "public" for item in evidence["evidence"]))
        with self.database.connect(readonly=True) as connection:
            plan = " ".join(row["detail"] for row in connection.execute(
                "EXPLAIN QUERY PLAN SELECT * FROM clutch_index_entries WHERE generation_id=? AND category=? ORDER BY rank",
                (result["generation"]["id"], "important_people"),
            ))
        self.assertIn("idx_clutch_index_generation_category_rank", plan)


class ClutchIndexApiTests(ClutchIndexTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.seed_world()
        self.index = ClutchIndexService(self.database).refresh()
        self.server = create_server(self.database, port=0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        super().tearDown()

    def test_page_snapshot_filters_and_evidence_are_read_only(self) -> None:
        with urllib.request.urlopen(f"{self.base}/index", timeout=3) as response:
            html = response.read().decode()
        with urllib.request.urlopen(f"{self.base}/api/v1/clutch-index?scope=public", timeout=3) as response:
            payload = json.load(response)
        entry_id = payload["entries"][0]["id"]
        with urllib.request.urlopen(f"{self.base}/api/v1/clutch-index/evidence?entry_id={entry_id}", timeout=3) as response:
            evidence = json.load(response)
        self.assertIn("working world", html)
        self.assertNotIn("https://", html)
        self.assertEqual(["Ada"], [item["label"] for item in payload["entries"]])
        self.assertTrue(evidence["evidence"])
        request = urllib.request.Request(f"{self.base}/api/v1/clutch-index", data=b"{}", method="POST")
        with self.assertRaises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(request, timeout=2)
        self.assertEqual(405, error.exception.code)
        error.exception.close()

    def test_invalid_filters_fail_closed(self) -> None:
        with self.assertRaises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(f"{self.base}/api/v1/clutch-index?category=psyche", timeout=3)
        self.assertEqual(400, error.exception.code)
        error.exception.close()


if __name__ == "__main__":
    unittest.main()
