from __future__ import annotations

import asyncio
import hashlib
import json
import socket
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from brainclutch.database import BrainclutchDatabase
from brainclutch.ingestion import IngestionService, detect_connector
from brainclutch.local_connectors import (
    ChatGPTExportConnector,
    GenericAITranscriptConnector,
    LocalFileConnector,
    ObsidianConnector,
)
from brainclutch.paths import BrainclutchPaths


def tree_hashes(root: Path) -> dict[str, str]:
    return {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file() and not path.is_symlink()
    }


class PhaseTwoTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.source = self.root / "source"
        self.source.mkdir()
        self.paths = BrainclutchPaths.from_root(self.root / "brainclutch-data").ensure()
        self.database = BrainclutchDatabase(self.paths.database)
        self.database.migrate()
        self.ingestion = IngestionService(self.database, self.paths)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def ingest(self, connector):
        return asyncio.run(self.ingestion.ingest(connector))


class LocalFileConnectorTests(PhaseTwoTestCase):
    def test_txt_markdown_and_json_are_imported_without_source_changes(self) -> None:
        (self.source / "plain.txt").write_text("Private local evidence", encoding="utf-8")
        (self.source / "note.md").write_text("# Project\nWorks with [[Brainclutch]].", encoding="utf-8")
        (self.source / "data.json").write_text(json.dumps({"topic": "offline AI"}), encoding="utf-8")
        (self.source / "ignored.csv").write_text("not,in,phase2", encoding="utf-8")
        before = tree_hashes(self.source)

        summary = self.ingest(LocalFileConnector(self.source))

        self.assertEqual(before, tree_hashes(self.source))
        self.assertEqual(3, summary.files_read)
        self.assertEqual(3, summary.records_created)
        self.assertEqual(3, summary.observations_created)
        self.assertTrue(summary.source_files_unchanged)
        self.assertEqual(3, self.database.stats()["episodes"])
        self.assertEqual(1, len(self.database.search_observations("Brainclutch")))
        with self.database.connect(readonly=True) as connection:
            mentions = json.loads(
                connection.execute(
                    "SELECT entity_mentions FROM observations WHERE text LIKE '%Brainclutch%'"
                ).fetchone()[0]
            )
            evidence_paths = [Path(row[0]) for row in connection.execute("SELECT local_evidence_path FROM source_records")]
        self.assertEqual(["Brainclutch"], mentions)
        self.assertTrue(all(self.paths.evidence in path.parents for path in evidence_paths))

    def test_import_makes_zero_outbound_connections(self) -> None:
        (self.source / "offline.txt").write_text("Works without the internet", encoding="utf-8")
        outbound: list[object] = []
        original_connect = socket.socket.connect

        def guarded_connect(sock, address):
            if not isinstance(address, tuple) or address[0] not in {"127.0.0.1", "localhost", "::1"}:
                outbound.append(address)
            return original_connect(sock, address)

        with patch.object(socket.socket, "connect", guarded_connect):
            summary = self.ingest(LocalFileConnector(self.source))
        self.assertEqual(1, summary.records_created)
        self.assertEqual([], outbound)

    def test_app_owned_data_inside_source_tree_is_never_reingested(self) -> None:
        nested_paths = BrainclutchPaths.from_root(self.source / ".brainclutch").ensure()
        nested_database = BrainclutchDatabase(nested_paths.database)
        nested_database.migrate()
        (self.source / "real-note.md").write_text("Only this source belongs in memory", encoding="utf-8")
        (nested_paths.evidence / "old.md").write_text("Generated evidence", encoding="utf-8")
        nested_summary = asyncio.run(
            IngestionService(nested_database, nested_paths).ingest(LocalFileConnector(self.source))
        )
        self.assertEqual(1, nested_summary.files_read)
        self.assertEqual(1, nested_summary.records_created)

    def test_reimport_is_idempotent_and_changed_content_creates_a_new_version(self) -> None:
        note = self.source / "note.txt"
        note.write_text("version one", encoding="utf-8")
        first = self.ingest(LocalFileConnector(note))
        duplicate = self.ingest(LocalFileConnector(note))
        note.write_text("version two", encoding="utf-8")
        changed = self.ingest(LocalFileConnector(note))
        self.assertEqual(1, first.records_created)
        self.assertEqual(1, duplicate.records_skipped)
        self.assertEqual(1, changed.records_created)
        self.assertEqual(2, self.database.stats()["source_records"])


class ObsidianConnectorTests(PhaseTwoTestCase):
    def test_vault_metadata_is_ignored_and_notes_are_read_only(self) -> None:
        (self.source / ".obsidian").mkdir()
        (self.source / ".obsidian" / "workspace.json").write_text("{}", encoding="utf-8")
        (self.source / "Projects").mkdir()
        (self.source / "Projects" / "Brainclutch.md").write_text("# Brainclutch\nLocal first.", encoding="utf-8")
        before = tree_hashes(self.source)
        connector = detect_connector(self.source)
        self.assertIsInstance(connector, ObsidianConnector)
        summary = self.ingest(connector)
        self.assertEqual(before, tree_hashes(self.source))
        self.assertEqual(1, summary.records_created)
        with self.database.connect(readonly=True) as connection:
            row = connection.execute("SELECT connector_id, external_id FROM source_records").fetchone()
        self.assertEqual("obsidian", row["connector_id"])
        self.assertEqual("Projects/Brainclutch.md", row["external_id"])


class ChatGPTConnectorTests(PhaseTwoTestCase):
    def fixture(self) -> Path:
        def conversation(identifier: str, title: str, timestamp: int):
            return {
                "id": identifier,
                "title": title,
                "create_time": timestamp,
                "current_node": f"{identifier}-assistant",
                "mapping": {
                    f"{identifier}-root": {"id": f"{identifier}-root", "parent": None, "message": None},
                    f"{identifier}-user": {
                        "id": f"{identifier}-user",
                        "parent": f"{identifier}-root",
                        "message": {
                            "id": f"{identifier}-m1",
                            "author": {"role": "user"},
                            "create_time": timestamp,
                            "content": {"content_type": "text", "parts": [f"Question in {title}"]},
                        },
                    },
                    f"{identifier}-assistant": {
                        "id": f"{identifier}-assistant",
                        "parent": f"{identifier}-user",
                        "message": {
                            "id": f"{identifier}-m2",
                            "author": {"role": "assistant"},
                            "create_time": timestamp + 1,
                            "content": {"content_type": "text", "parts": [f"Answer in {title}"]},
                        },
                    },
                    f"{identifier}-unused-branch": {
                        "id": f"{identifier}-unused-branch",
                        "parent": f"{identifier}-user",
                        "message": {
                            "id": f"{identifier}-unused",
                            "author": {"role": "assistant"},
                            "content": {"parts": ["Unused branch"]},
                        },
                    },
                },
            }

        path = self.source / "conversations.json"
        path.write_text(
            json.dumps([conversation("one", "First project", 1700000000), conversation("two", "Second project", 1700001000)]),
            encoding="utf-8",
        )
        return path

    def test_conversations_messages_timestamps_and_sessions_are_preserved(self) -> None:
        path = self.fixture()
        before = tree_hashes(self.source)
        connector = detect_connector(path)
        self.assertIsInstance(connector, ChatGPTExportConnector)
        summary = self.ingest(connector)
        self.assertEqual(before, tree_hashes(self.source))
        self.assertEqual(2, summary.records_created)
        self.assertEqual(4, summary.observations_created)
        with self.database.connect(readonly=True) as connection:
            sessions = connection.execute(
                "SELECT session_id, COUNT(*) AS messages FROM observations GROUP BY session_id ORDER BY session_id"
            ).fetchall()
            unused = connection.execute("SELECT COUNT(*) FROM observations WHERE text = 'Unused branch'").fetchone()[0]
            timestamps = connection.execute("SELECT COUNT(*) FROM observations WHERE timestamp IS NOT NULL").fetchone()[0]
        self.assertEqual([("chatgpt:one", 2), ("chatgpt:two", 2)], [(row[0], row[1]) for row in sessions])
        self.assertEqual(0, unused)
        self.assertEqual(4, timestamps)


class GenericTranscriptTests(PhaseTwoTestCase):
    def test_claude_shaped_json_and_markdown_transcripts_are_normalized(self) -> None:
        claude = self.source / "claude.json"
        claude.write_text(
            json.dumps(
                {
                    "conversations": [
                        {
                            "uuid": "claude-1",
                            "name": "Claude planning",
                            "created_at": "2026-01-02T03:04:05Z",
                            "chat_messages": [
                                {"uuid": "a", "sender": "human", "text": "Plan locally"},
                                {"uuid": "b", "sender": "assistant", "text": "Local plan"},
                            ],
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )
        markdown = self.source / "other.md"
        markdown.write_text("User: Remember this\n\nAssistant: Stored locally", encoding="utf-8")
        before = tree_hashes(self.source)
        json_summary = self.ingest(GenericAITranscriptConnector(claude))
        markdown_summary = self.ingest(GenericAITranscriptConnector(markdown))
        self.assertEqual(before, tree_hashes(self.source))
        self.assertEqual(2, json_summary.observations_created)
        self.assertEqual(2, markdown_summary.observations_created)
        with self.database.connect(readonly=True) as connection:
            roles = {
                json.loads(row[0])["role"]
                for row in connection.execute("SELECT structured_metadata FROM observations")
            }
        self.assertTrue({"human", "assistant", "user"} <= roles)

    def test_non_transcript_json_remains_a_local_document(self) -> None:
        path = self.source / "data.json"
        path.write_text(json.dumps({"messages": "not a conversation", "value": 3}), encoding="utf-8")
        self.assertIsInstance(detect_connector(path), LocalFileConnector)


if __name__ == "__main__":
    unittest.main()
