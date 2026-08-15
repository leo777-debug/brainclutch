from __future__ import annotations

import hashlib
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from brainclutch.database import BrainclutchDatabase
from brainclutch.models import (
    ClaimStatus,
    EntityInput,
    EpisodeInput,
    NoteInput,
    NoteState,
    ObservationInput,
    OwnerScope,
    SignalInput,
    SourceRecordInput,
)
from brainclutch.paths import BrainclutchPaths
from brainclutch.search import LocalSearchEngine, SearchRequest
from brainclutch.server import create_server


class SearchTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.paths = BrainclutchPaths.from_root(self.root / "data").ensure()
        self.database = BrainclutchDatabase(self.paths.database)
        self.database.migrate()
        self.search = LocalSearchEngine(self.database)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def source(self, name: str, *, connector: str = "local-files", source_type: str = "document", scope: OwnerScope = OwnerScope.PRIVATE) -> str:
        return self.database.add_source_record(
            SourceRecordInput(
                connector_id=connector,
                source_type=source_type,
                source_uri=(self.root / name).resolve().as_uri(),
                content_hash=hashlib.sha256(name.encode()).hexdigest(),
                owner_scope=scope,
            )
        )

    def observation(
        self,
        source_id: str,
        text: str,
        *,
        timestamp: str,
        entity: str | None = None,
        project: str | None = None,
        importance: float = 0.5,
    ) -> str:
        return self.database.add_observation(
            ObservationInput(
                source_record_id=source_id,
                text=text,
                timestamp=timestamp,
                entity_mentions=[entity] if entity else [],
                structured_metadata={"project": project} if project else {},
                importance=importance,
                session_id=f"session:{source_id}",
            )
        )


class UnifiedIndexTests(SearchTestCase):
    def test_all_phase_one_memory_types_enter_the_unified_index(self) -> None:
        source_id = self.source("memory.md")
        observation_id = self.observation(
            source_id,
            "Brainclutch evidence",
            timestamp="2026-04-02T12:00:00+00:00",
        )
        self.database.add_episode(
            EpisodeInput(
                title="Brainclutch session",
                summary="An evidence-backed project session",
                source_record_id=source_id,
                timestamp="2026-04-02T12:00:00+00:00",
            )
        )
        self.database.add_entity(
            EntityInput(type="Project", canonical_name="Brainclutch"),
            [observation_id],
        )
        self.database.add_signal(
            SignalInput(
                type="recurring_interest",
                statement="Brainclutch appears repeatedly.",
                confidence=0.8,
                first_observed="2026-04-02T12:00:00+00:00",
                last_observed="2026-04-03T12:00:00+00:00",
                supporting_observation_ids=[observation_id],
                inference_method="test",
            )
        )
        self.database.add_note(
            NoteInput(type="Project", title="Brainclutch roadmap", content="Search milestone", state=NoteState.ACTIVE)
        )

        response = self.search.search(SearchRequest(query="Brainclutch", limit=20))

        self.assertEqual({"observation", "episode", "entity", "signal", "note"}, {item["memory_type"] for item in response.results})
        self.assertEqual("entity", response.results[0]["memory_type"], "title-weighted BM25 should rank the canonical entity first")
        signal = next(item for item in response.results if item["memory_type"] == "signal")
        entity = next(item for item in response.results if item["memory_type"] == "entity")
        self.assertEqual("algorithmic", signal["owner_scope"])
        self.assertEqual("inferred", signal["claim_status"])
        self.assertEqual(source_id, signal["source_record_id"])
        self.assertEqual(source_id, entity["source_record_id"])

    def test_exact_phrase_does_not_match_separated_words(self) -> None:
        first = self.source("exact.txt")
        second = self.source("separated.txt")
        self.observation(first, "local memory is private", timestamp="2026-01-01T00:00:00+00:00")
        self.observation(second, "local evidence makes memory private", timestamp="2026-01-02T00:00:00+00:00")
        exact = self.search.search(SearchRequest(query="local memory", mode="exact"))
        full_text = self.search.search(SearchRequest(query="local memory", mode="full_text"))
        self.assertEqual(1, exact.total)
        self.assertEqual(2, full_text.total)

    def test_existing_records_are_backfilled_when_phase_three_migrates(self) -> None:
        legacy_root = self.root / "legacy"
        legacy_database = BrainclutchDatabase(legacy_root / "brainclutch.db")
        migration = Path(__file__).parents[1] / "brainclutch" / "migrations" / "0001_phase1.sql"
        with legacy_database.connect() as connection:
            connection.executescript(migration.read_text(encoding="utf-8"))
            legacy_database._seed_defaults(connection)
        source_id = legacy_database.add_source_record(
            SourceRecordInput(
                connector_id="brainclutch-core",
                source_type="legacy",
                source_uri="test://legacy",
                content_hash="legacy-hash",
            )
        )
        legacy_database.add_observation(
            ObservationInput(source_record_id=source_id, text="migration backfill proof")
        )
        legacy_database.migrate()
        response = LocalSearchEngine(legacy_database).search(SearchRequest(query="backfill"))
        self.assertEqual(1, response.total)


class FilterTests(SearchTestCase):
    def setUp(self) -> None:
        super().setUp()
        local = self.source("alpha.md", connector="local-files", source_type="document")
        chat = self.source("chat.json", connector="chatgpt-export", source_type="ai_conversation")
        public = self.source("public.json", connector="generic-ai-transcript", source_type="ai_conversation", scope=OwnerScope.PUBLIC)
        self.observation(
            local,
            "Alpha local research with Ada",
            timestamp="2026-01-10T10:00:00+00:00",
            entity="Ada Lovelace",
            project="Ophanim",
            importance=0.92,
        )
        self.observation(
            chat,
            "Alpha chat about a different project",
            timestamp="2026-03-10T10:00:00+00:00",
            entity="Grace Hopper",
            project="Brainclutch",
            importance=0.45,
        )
        self.observation(
            public,
            "Alpha public transcript",
            timestamp="2026-05-10T10:00:00+00:00",
            importance=0.7,
        )

    def assertOne(self, **kwargs: object) -> dict[str, object]:
        response = self.search.search(SearchRequest(query="Alpha", **kwargs))
        self.assertEqual(1, response.total)
        return response.results[0]

    def test_connector_source_type_source_path_and_memory_filters(self) -> None:
        self.assertEqual("chatgpt-export", self.assertOne(connector_id="chatgpt-export")["connector_id"])
        self.assertEqual("public", self.assertOne(owner_scope="public")["owner_scope"])
        self.assertEqual("document", self.assertOne(source_type="document")["source_type"])
        self.assertIn("alpha.md", self.assertOne(source="alpha.md")["source_uri"])
        self.assertEqual("observation", self.assertOne(memory_types=("observation",), connector_id="local-files")["memory_type"])

    def test_date_entity_project_status_and_confidence_filters(self) -> None:
        self.assertEqual("Ada Lovelace", json.loads(self.assertOne(entity="ada lovelace")["entity_terms"])[0])
        self.assertEqual("local-files", self.assertOne(project="ophanim")["connector_id"])
        self.assertEqual("chatgpt-export", self.assertOne(date_from="2026-03-01", date_to="2026-04-01")["connector_id"])
        self.assertEqual("observed", self.assertOne(claim_status="observed", min_confidence=0.9)["claim_status"])

    def test_combined_filters_can_browse_without_search_text(self) -> None:
        response = self.search.search(
            SearchRequest(
                connector_id="local-files",
                date_from="2026-01-01",
                date_to="2026-02-01",
                memory_types=("observation",),
            )
        )
        self.assertEqual(1, response.total)


class SearchSafetyAndPaginationTests(SearchTestCase):
    def test_hostile_fts_text_is_treated_as_search_data(self) -> None:
        source_id = self.source("safe.txt")
        self.observation(source_id, "ordinary evidence", timestamp="2026-01-01T00:00:00+00:00")
        response = self.search.search(SearchRequest(query='" OR *); DROP TABLE source_records; --'))
        self.assertEqual(0, response.total)
        with self.database.connect(readonly=True) as connection:
            self.assertEqual(1, connection.execute("SELECT COUNT(*) FROM source_records").fetchone()[0])

    def test_limit_offset_and_total_are_stable(self) -> None:
        for index in range(7):
            source_id = self.source(f"page-{index}.txt")
            self.observation(source_id, f"pagination evidence {index}", timestamp=f"2026-01-{index + 1:02d}T00:00:00+00:00")
        first = self.search.search(SearchRequest(query="pagination", limit=3))
        second = self.search.search(SearchRequest(query="pagination", limit=3, offset=3))
        self.assertEqual(7, first.total)
        self.assertEqual(3, len(first.results))
        self.assertEqual(3, len(second.results))
        self.assertTrue({item["memory_id"] for item in first.results}.isdisjoint(item["memory_id"] for item in second.results))

    def test_filter_index_is_used_for_representative_browse_query(self) -> None:
        with self.database.connect(readonly=True) as connection:
            plan = " ".join(
                row[3]
                for row in connection.execute(
                    "EXPLAIN QUERY PLAN SELECT * FROM search_documents "
                    "WHERE memory_type = 'observation' AND connector_id = 'local-files'"
                )
            )
        self.assertIn("idx_search_documents_filters", plan)


class SearchApiTests(SearchTestCase):
    def setUp(self) -> None:
        super().setUp()
        source_id = self.source("api.txt")
        self.observation(source_id, "API evidence result", timestamp="2026-06-01T00:00:00+00:00")
        self.source_id = source_id
        self.server = create_server(self.database, port=0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        super().tearDown()

    def get_json(self, path: str) -> dict[str, object]:
        with urllib.request.urlopen(f"{self.base_url}{path}", timeout=2) as response:
            return json.load(response)

    def test_search_options_and_evidence_endpoints(self) -> None:
        search = self.get_json("/api/v1/search?q=API&type=observation&connector=local-files")
        options = self.get_json("/api/v1/search/options")
        evidence = self.get_json(
            "/api/v1/search/evidence?" + urllib.parse.urlencode({"source_record_id": self.source_id})
        )
        self.assertEqual(1, search["total"])
        self.assertIn("memory_types", options)
        self.assertEqual(self.source_id, evidence["id"])
        self.assertEqual(1, len(evidence["observations"]))

    def test_search_page_is_local_and_invalid_filters_fail_closed(self) -> None:
        with urllib.request.urlopen(f"{self.base_url}/search", timeout=2) as response:
            html = response.read().decode("utf-8")
        self.assertIn("Find the evidence", html)
        self.assertNotIn("https://", html)
        with self.assertRaises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(f"{self.base_url}/api/v1/search?scope=unauthorized", timeout=2)
        self.assertEqual(400, error.exception.code)
        error.exception.close()


if __name__ == "__main__":
    unittest.main()
