from __future__ import annotations

import asyncio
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
from brainclutch.graph_timeline import GraphRequest, GraphTimelineEngine, TimelineRequest
from brainclutch.ingestion import IngestionService
from brainclutch.local_connectors import ObsidianConnector
from brainclutch.models import (
    ClaimStatus,
    EdgeInput,
    EntityInput,
    EpisodeInput,
    ObservationInput,
    SourceRecordInput,
)
from brainclutch.paths import BrainclutchPaths
from brainclutch.server import create_server


class GraphTimelineTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.paths = BrainclutchPaths.from_root(self.root / "data").ensure()
        self.database = BrainclutchDatabase(self.paths.database)
        self.database.migrate()
        self.engine = GraphTimelineEngine(self.database)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def source(self, name: str, connector: str = "local-files", source_type: str = "document") -> str:
        return self.database.add_source_record(
            SourceRecordInput(
                connector_id=connector,
                source_type=source_type,
                source_uri=(self.root / name).resolve().as_uri(),
                content_hash=hashlib.sha256(name.encode()).hexdigest(),
            )
        )

    def observation(
        self,
        source_id: str,
        text: str,
        timestamp: str,
        *,
        session: str,
        entity: str | None = None,
        project: str | None = None,
    ) -> str:
        return self.database.add_observation(
            ObservationInput(
                source_record_id=source_id,
                text=text,
                timestamp=timestamp,
                session_id=session,
                entity_mentions=[entity] if entity else [],
                structured_metadata={"project": project} if project else {},
            )
        )


class GraphTests(GraphTimelineTestCase):
    def setUp(self) -> None:
        super().setUp()
        local = self.source("graph.md")
        chat = self.source("chat.json", connector="chatgpt-export", source_type="ai_conversation")
        self.local_observation = self.observation(
            local,
            "Brainclutch uses SQLite for a local graph",
            "2026-01-05T10:00:00+00:00",
            session="local-session",
        )
        self.chat_observation = self.observation(
            chat,
            "Brainclutch relates to local AI",
            "2026-05-05T10:00:00+00:00",
            session="chat-session",
        )
        self.brainclutch = self.database.add_entity(
            EntityInput(type="Project", canonical_name="Brainclutch", confidence=1.0),
            [self.local_observation, self.chat_observation],
        )
        self.sqlite = self.database.add_entity(
            EntityInput(type="Technology", canonical_name="SQLite", confidence=0.95),
            [self.local_observation],
        )
        self.local_ai = self.database.add_entity(
            EntityInput(type="Topic", canonical_name="Local AI", confidence=0.7, claim_status=ClaimStatus.INFERRED),
            [self.chat_observation],
        )
        self.ollama = self.database.add_entity(
            EntityInput(type="Technology", canonical_name="Ollama", confidence=0.75),
            [self.chat_observation],
        )
        self.uses = self.database.add_edge(
            EdgeInput(
                from_entity_id=self.brainclutch,
                relationship="USES",
                to_entity_id=self.sqlite,
                confidence=0.98,
                claim_status=ClaimStatus.OBSERVED,
            ),
            [self.local_observation],
        )
        self.relates = self.database.add_edge(
            EdgeInput(
                from_entity_id=self.brainclutch,
                relationship="RELATES_TO",
                to_entity_id=self.local_ai,
                confidence=0.72,
                claim_status=ClaimStatus.INFERRED,
            ),
            [self.chat_observation],
        )
        self.confirmed = self.database.add_edge(
            EdgeInput(
                from_entity_id=self.local_ai,
                relationship="RUNS_WITH",
                to_entity_id=self.ollama,
                confidence=0.9,
                claim_status=ClaimStatus.USER_CONFIRMED,
            ),
            [self.chat_observation],
        )

    def test_graph_returns_typed_nodes_links_and_evidence_counts(self) -> None:
        graph = self.engine.graph(GraphRequest(limit=20))
        self.assertEqual(4, len(graph.nodes))
        self.assertEqual(3, len(graph.edges))
        self.assertEqual({"USES", "RELATES_TO", "RUNS_WITH"}, {edge["relationship"] for edge in graph.edges})
        self.assertTrue(all(edge["evidence_count"] == 1 for edge in graph.edges))
        project = next(node for node in graph.nodes if node["id"] == self.brainclutch)
        self.assertEqual("Project", project["type"])
        self.assertEqual(2, project["degree"])
        self.assertEqual({"local-files", "chatgpt-export"}, set(project["connectors"]))

    def test_bounded_neighbor_expansion_preserves_graph_distance(self) -> None:
        one_hop = self.engine.graph(GraphRequest(center_id=self.sqlite, depth=1, limit=20))
        two_hops = self.engine.graph(GraphRequest(center_id=self.sqlite, depth=2, limit=20))
        self.assertEqual({self.sqlite, self.brainclutch}, {node["id"] for node in one_hop.nodes})
        self.assertEqual({self.sqlite, self.brainclutch, self.local_ai}, {node["id"] for node in two_hops.nodes})
        self.assertNotIn(self.ollama, {node["id"] for node in two_hops.nodes})

    def test_graph_filters_inferred_confirmed_connector_date_type_and_confidence(self) -> None:
        observed = self.engine.graph(GraphRequest(include_inferred=False, limit=20))
        confirmed = self.engine.graph(GraphRequest(confirmed_only=True, limit=20))
        local = self.engine.graph(GraphRequest(connector_id="local-files", limit=20))
        recent = self.engine.graph(GraphRequest(date_from="2026-04-01", limit=20))
        technologies = self.engine.graph(GraphRequest(entity_type="Technology", min_confidence=0.8, limit=20))
        self.assertNotIn(self.relates, {edge["id"] for edge in observed.edges})
        self.assertEqual({self.confirmed}, {edge["id"] for edge in confirmed.edges})
        self.assertEqual({self.brainclutch, self.sqlite}, {node["id"] for node in local.nodes})
        self.assertEqual({self.brainclutch, self.local_ai, self.ollama}, {node["id"] for node in recent.nodes})
        self.assertEqual({self.sqlite}, {node["id"] for node in technologies.nodes})

    def test_edge_evidence_explains_relationship_and_source(self) -> None:
        evidence = self.engine.edge_evidence(self.uses)
        self.assertEqual("Brainclutch", evidence["source_name"])
        self.assertEqual("SQLite", evidence["target_name"])
        self.assertEqual("USES", evidence["relationship"])
        self.assertEqual(1, len(evidence["evidence"]))
        self.assertEqual("local-files", evidence["evidence"][0]["connector_id"])
        self.assertIn("uses SQLite", evidence["evidence"][0]["text"])

    def test_graph_request_bounds_fail_closed(self) -> None:
        with self.assertRaises(ValueError):
            self.engine.graph(GraphRequest(depth=8))
        with self.assertRaises(ValueError):
            self.engine.graph(GraphRequest(limit=1000))

    def test_obsidian_import_projects_observed_source_and_unresolved_mention_nodes(self) -> None:
        vault = self.root / "vault"
        (vault / ".obsidian").mkdir(parents=True)
        (vault / "Project.md").write_text("Working on [[Brainclutch]].", encoding="utf-8")
        summary = asyncio.run(IngestionService(self.database, self.paths).ingest(ObsidianConnector(vault)))
        graph = self.engine.graph(GraphRequest(query="Brainclutch", limit=20))
        full_graph = self.engine.graph(GraphRequest(limit=20))
        self.assertEqual(1, summary.records_created)
        imported_mention = next(node for node in graph.nodes if node["type"] == "Mention")
        self.assertEqual(1, imported_mention["degree"])
        mention = next(node for node in full_graph.nodes if node["type"] == "Mention")
        self.assertEqual("Brainclutch", mention["canonical_name"])
        self.assertEqual("unresolved", mention["properties"]["identity_status"])
        projected = next(edge for edge in full_graph.edges if edge["relationship"] == "MENTIONS")
        self.assertEqual("observed", projected["claim_status"])
        self.assertEqual(1, projected["evidence_count"])


class TimelineTests(GraphTimelineTestCase):
    def setUp(self) -> None:
        super().setUp()
        local = self.source("timeline.md")
        chat = self.source("conversations.json", connector="chatgpt-export", source_type="ai_conversation")
        self.observation(local, "Ophanim logistics research with Ada", "2026-01-05T10:00:00+00:00", session="note-a", entity="Ada", project="Ophanim")
        self.observation(chat, "Brainclutch local AI topic", "2026-01-05T12:00:00+00:00", session="chat-a", entity="Local AI", project="Brainclutch")
        self.observation(chat, "Second separate AI session", "2026-02-12T12:00:00+00:00", session="chat-b", entity="Ollama", project="Brainclutch")
        self.database.add_episode(EpisodeInput(title="Ophanim note", summary="Logistics project research", source_record_id=local, timestamp="2026-01-05T10:00:00+00:00", session_id="note-a"))
        self.database.add_episode(EpisodeInput(title="First AI conversation", summary="Local AI planning", source_record_id=chat, timestamp="2026-01-05T12:00:00+00:00", session_id="chat-a"))
        self.database.add_episode(EpisodeInput(title="Second AI conversation", summary="Ollama follow-up", source_record_id=chat, timestamp="2026-02-12T12:00:00+00:00", session_id="chat-b"))

    def test_day_week_month_and_year_grouping(self) -> None:
        day = self.engine.timeline(TimelineRequest(granularity="day"))
        week = self.engine.timeline(TimelineRequest(granularity="week"))
        month = self.engine.timeline(TimelineRequest(granularity="month"))
        year = self.engine.timeline(TimelineRequest(granularity="year"))
        self.assertEqual(2, len(day["groups"]))
        self.assertEqual(2, len(week["groups"]))
        self.assertEqual(["2026-02", "2026-01"], [group["key"] for group in month["groups"]])
        self.assertEqual(1, len(year["groups"]))

    def test_unrelated_sessions_on_same_day_are_never_collapsed(self) -> None:
        timeline = self.engine.timeline(TimelineRequest(granularity="day", date_to="2026-01-31"))
        january_fifth = next(group for group in timeline["groups"] if group["key"] == "2026-01-05")
        self.assertEqual(2, len(january_fifth["episodes"]))
        self.assertEqual({"note-a", "chat-a"}, {episode["session_id"] for episode in january_fifth["episodes"]})

    def test_timeline_filters_source_project_topic_entity_date_and_query(self) -> None:
        chat = self.engine.timeline(TimelineRequest(connector_id="chatgpt-export"))
        document = self.engine.timeline(TimelineRequest(source_type="document"))
        project = self.engine.timeline(TimelineRequest(project="Ophanim"))
        topic = self.engine.timeline(TimelineRequest(topic="Ollama"))
        entity = self.engine.timeline(TimelineRequest(entity="Ada"))
        dated = self.engine.timeline(TimelineRequest(date_from="2026-02-01"))
        query = self.engine.timeline(TimelineRequest(query="follow-up"))
        self.assertEqual(2, chat["total"])
        self.assertEqual(1, document["total"])
        self.assertEqual(1, project["total"])
        self.assertEqual(1, topic["total"])
        self.assertEqual(1, entity["total"])
        self.assertEqual(1, dated["total"])
        self.assertEqual(1, query["total"])


class GraphTimelineApiTests(GraphTimelineTestCase):
    def setUp(self) -> None:
        super().setUp()
        source = self.source("api.md")
        observation = self.observation(source, "API graph evidence", "2026-03-01T00:00:00+00:00", session="api")
        first = self.database.add_entity(EntityInput(type="Project", canonical_name="API Project"), [observation])
        second = self.database.add_entity(EntityInput(type="Topic", canonical_name="API Topic"), [observation])
        self.edge = self.database.add_edge(EdgeInput(from_entity_id=first, relationship="MENTIONS", to_entity_id=second), [observation])
        self.database.add_episode(EpisodeInput(title="API Episode", summary="Timeline evidence", source_record_id=source, timestamp="2026-03-01T00:00:00+00:00", session_id="api"))
        self.server = create_server(self.database, port=0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self) -> None:
        self.server.shutdown(); self.server.server_close(); self.thread.join(timeout=2)
        super().tearDown()

    def json(self, path: str):
        with urllib.request.urlopen(f"{self.base_url}{path}", timeout=2) as response:
            return json.load(response)

    def test_graph_timeline_and_edge_evidence_apis(self) -> None:
        graph = self.json("/api/v1/graph")
        timeline = self.json("/api/v1/timeline?granularity=day")
        edge = self.json("/api/v1/graph/edge-evidence?" + urllib.parse.urlencode({"edge_id": self.edge}))
        self.assertEqual(3, len(graph["nodes"]))
        self.assertEqual(1, timeline["total"])
        self.assertEqual("MENTIONS", edge["relationship"])

    def test_graph_and_timeline_pages_are_local_and_invalid_requests_fail_closed(self) -> None:
        for path, text in (("/graph", "See how your world"), ("/timeline", "Your history")):
            with urllib.request.urlopen(f"{self.base_url}{path}", timeout=2) as response:
                html = response.read().decode("utf-8")
            self.assertIn(text, html)
            self.assertNotIn("https://", html)
        with self.assertRaises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(f"{self.base_url}/api/v1/graph?depth=99", timeout=2)
        self.assertEqual(400, error.exception.code); error.exception.close()


if __name__ == "__main__":
    unittest.main()
