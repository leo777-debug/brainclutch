from __future__ import annotations

import asyncio
import hashlib
import json
import os
import socket
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from email.message import EmailMessage
from pathlib import Path
from unittest.mock import patch

from brainclutch.database import BrainclutchDatabase
from brainclutch.ingestion import IngestionService, detect_connector
from brainclutch.local_connectors import (
    BrowserHistoryConnector,
    EmailArchiveConnector,
    SocialExportConnector,
)
from brainclutch.paths import BrainclutchPaths


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def chrome_time(moment: datetime) -> int:
    origin = datetime(1601, 1, 1, tzinfo=UTC)
    return int((moment - origin).total_seconds() * 1_000_000)


class ConnectorTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.source = self.root / "source"
        self.source.mkdir()
        self.paths = BrainclutchPaths.from_root(self.root / "data").ensure()
        self.database = BrainclutchDatabase(self.paths.database)
        self.database.migrate()
        self.ingestion = IngestionService(self.database, self.paths)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def ingest(self, connector):
        return asyncio.run(self.ingestion.ingest(connector))

    def make_chromium(self, name: str = "History") -> Path:
        path = self.source / name
        connection = sqlite3.connect(path)
        connection.executescript(
            "CREATE TABLE urls(id INTEGER PRIMARY KEY, url TEXT, title TEXT);"
            "CREATE TABLE visits(id INTEGER PRIMARY KEY, url INTEGER, visit_time INTEGER, transition INTEGER);"
        )
        moment = datetime(2026, 8, 14, 10, 30, tzinfo=UTC)
        rows = [
            (1, "https://example.com/projects?q=brainclutch#private-fragment", "Project research"),
            (2, "file:///C:/Users/private/secret.txt", "Local secret"),
            (3, "https://user:password@example.net/account", "Account page"),
        ]
        connection.executemany("INSERT INTO urls VALUES (?, ?, ?)", rows)
        connection.executemany(
            "INSERT INTO visits VALUES (?, ?, ?, ?)",
            [(index, index, chrome_time(moment), 1) for index in range(1, 4)],
        )
        connection.commit()
        connection.close()
        return path

    def make_firefox(self) -> Path:
        path = self.source / "places.sqlite"
        connection = sqlite3.connect(path)
        connection.executescript(
            "CREATE TABLE moz_places(id INTEGER PRIMARY KEY, url TEXT, title TEXT);"
            "CREATE TABLE moz_historyvisits(id INTEGER PRIMARY KEY, place_id INTEGER, visit_date INTEGER, visit_type INTEGER);"
        )
        moment = datetime(2026, 8, 13, 9, 0, tzinfo=UTC)
        connection.execute("INSERT INTO moz_places VALUES (1, 'https://mozilla.org/firefox', 'Firefox')")
        connection.execute(
            "INSERT INTO moz_historyvisits VALUES (1, 1, ?, 1)",
            (int(moment.timestamp() * 1_000_000),),
        )
        connection.commit()
        connection.close()
        return path

    def make_email(self, name: str = "message.eml", *, subject: str = "Brainclutch update") -> Path:
        message = EmailMessage()
        message["Subject"] = subject
        message["From"] = "Alice <alice@example.com>"
        message["To"] = "Leonard <leonard@example.net>"
        message["Date"] = "Fri, 14 Aug 2026 12:30:00 +0000"
        message["Message-ID"] = f"<{name}@example.com>"
        message.set_content("Offline email evidence")
        message.add_alternative(
            "<html><body><p>Rendered fallback</p><script>stealSecrets()</script></body></html>",
            subtype="html",
        )
        message.add_attachment(b"ATTACHMENT_SECRET", maintype="application", subtype="octet-stream", filename="secret.bin")
        path = self.source / name
        path.write_bytes(message.as_bytes())
        return path


class BrowserHistoryConnectorTests(ConnectorTestCase):
    def test_chromium_snapshot_is_private_sanitized_and_source_immutable(self) -> None:
        path = self.make_chromium()
        before = file_hash(path)
        connector = detect_connector(path)
        self.assertIsInstance(connector, BrowserHistoryConnector)
        summary = self.ingest(connector)
        self.assertEqual(before, file_hash(path))
        self.assertEqual(1, summary.records_created)
        self.assertEqual(2, summary.observations_created)
        with self.database.connect(readonly=True) as connection:
            rows = connection.execute(
                "SELECT o.text, o.structured_metadata, sr.owner_scope, sr.network_origin "
                "FROM observations o JOIN source_records sr ON sr.id=o.source_record_id ORDER BY o.text"
            ).fetchall()
        combined = "\n".join(row["text"] for row in rows)
        self.assertNotIn("file:///", combined)
        self.assertNotIn("password", combined)
        self.assertNotIn("private-fragment", combined)
        self.assertIn("q=brainclutch", combined)
        self.assertTrue(all(row["owner_scope"] == "private" for row in rows))
        self.assertTrue(all(row["network_origin"] == 0 for row in rows))

    def test_firefox_snapshot_schema_and_timestamp_are_supported(self) -> None:
        path = self.make_firefox()
        summary = self.ingest(BrowserHistoryConnector(path))
        self.assertEqual(1, summary.observations_created)
        with self.database.connect(readonly=True) as connection:
            row = connection.execute("SELECT timestamp, structured_metadata FROM observations").fetchone()
        self.assertTrue(row["timestamp"].startswith("2026-08-13T09:00:00"))
        self.assertEqual("firefox", json.loads(row["structured_metadata"])["browser_family"])

    def test_invalid_or_unsupported_database_fails_closed(self) -> None:
        invalid = self.source / "History"
        invalid.write_bytes(b"not sqlite")
        with self.assertRaisesRegex(ValueError, "SQLite"):
            self.ingest(BrowserHistoryConnector(invalid))


class EmailArchiveConnectorTests(ConnectorTestCase):
    def test_eml_import_preserves_headers_threads_and_ignores_attachment_content(self) -> None:
        path = self.make_email()
        before = file_hash(path)
        connector = detect_connector(path)
        self.assertIsInstance(connector, EmailArchiveConnector)
        summary = self.ingest(connector)
        duplicate = self.ingest(EmailArchiveConnector(path))
        self.assertEqual(before, file_hash(path))
        self.assertEqual(1, summary.records_created)
        self.assertEqual(1, duplicate.records_skipped)
        with self.database.connect(readonly=True) as connection:
            row = connection.execute(
                "SELECT o.text, o.entity_mentions, o.structured_metadata, o.session_id, sr.owner_scope "
                "FROM observations o JOIN source_records sr ON sr.id=o.source_record_id"
            ).fetchone()
        self.assertIn("Offline email evidence", row["text"])
        self.assertNotIn("ATTACHMENT_SECRET", row["text"])
        self.assertNotIn("stealSecrets", row["text"])
        self.assertEqual(["alice@example.com", "leonard@example.net"], json.loads(row["entity_mentions"]))
        self.assertTrue(json.loads(row["structured_metadata"])["has_attachments"])
        self.assertTrue(row["session_id"].startswith("email-thread:"))
        self.assertEqual("private", row["owner_scope"])

    def test_mbox_messages_remain_separate_records(self) -> None:
        first = self.make_email("first.eml", subject="First thread").read_bytes()
        second = self.make_email("second.eml", subject="Second thread").read_bytes()
        mbox = self.source / "mail.mbox"
        mbox.write_bytes(
            b"From alice@example.com Fri Aug 14 12:30:00 2026\n" + first + b"\n"
            b"From alice@example.com Fri Aug 14 13:30:00 2026\n" + second + b"\n"
        )
        summary = self.ingest(EmailArchiveConnector(mbox))
        self.assertEqual(2, summary.records_created)
        self.assertEqual(2, summary.observations_created)
        with self.database.connect(readonly=True) as connection:
            titles = {row[0] for row in connection.execute("SELECT title FROM episodes")}
        self.assertEqual({"First thread", "Second thread"}, titles)


class SocialExportConnectorTests(ConnectorTestCase):
    def test_x_javascript_instagram_json_and_linkedin_csv_are_normalized(self) -> None:
        twitter = self.source / "tweets.js"
        twitter.write_text(
            'window.YTD.tweets.part0 = [{"tweet":{"id_str":"1","full_text":"Building #Brainclutch with @friend","created_at":"2026-08-14T10:00:00Z"}}];',
            encoding="utf-8",
        )
        instagram_dir = self.source / "instagram-export"
        instagram_dir.mkdir()
        instagram = instagram_dir / "posts_1.json"
        instagram.write_text(
            json.dumps([{"media": [{"uri": "media/photo.jpg", "creation_timestamp": 1786705200, "title": "Local-first photo"}]}]),
            encoding="utf-8",
        )
        linkedin = self.source / "Shares.csv"
        linkedin.write_text(
            "Date,ShareCommentary,SharedUrl\n2026-08-13T09:00:00Z,Released Brainclutch,https://example.com/release\n",
            encoding="utf-8",
        )
        before = {path: file_hash(path) for path in (twitter, instagram, linkedin)}
        summaries = [
            self.ingest(detect_connector(twitter)),
            self.ingest(SocialExportConnector(instagram)),
            self.ingest(detect_connector(linkedin)),
        ]
        self.assertEqual(before, {path: file_hash(path) for path in before})
        self.assertEqual([1, 1, 1], [summary.observations_created for summary in summaries])
        with self.database.connect(readonly=True) as connection:
            platforms = {
                json.loads(row[0])["platform"]
                for row in connection.execute("SELECT structured_metadata FROM observations")
            }
            scopes = {row[0] for row in connection.execute("SELECT owner_scope FROM source_records")}
        self.assertEqual({"x-twitter", "instagram", "linkedin"}, platforms)
        self.assertEqual({"private"}, scopes)

    def test_oversize_post_text_is_bounded_and_deep_json_fails_closed(self) -> None:
        large = self.source / "posts.json"
        large.write_text(json.dumps([{"text": "x" * 150_000}]), encoding="utf-8")
        summary = self.ingest(SocialExportConnector(large))
        self.assertEqual(1, summary.observations_created)
        with self.database.connect(readonly=True) as connection:
            text = connection.execute("SELECT text FROM observations").fetchone()[0]
        self.assertEqual(100_000, len(text))

        deep = self.source / "tweets-deep.json"
        deep.write_text("[" * 2_000 + "]" * 2_000, encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "bounded valid JSON"):
            self.ingest(SocialExportConnector(deep))


class ConnectorBruteTests(ConnectorTestCase):
    def test_all_new_connectors_make_zero_socket_connections(self) -> None:
        history = self.make_chromium()
        email = self.make_email()
        social = self.source / "tweets.json"
        social.write_text(json.dumps([{"text": "Offline social evidence", "id": "1"}]), encoding="utf-8")

        outbound: list[object] = []
        original_connect = socket.socket.connect

        def guarded_connect(sock, address):
            if not isinstance(address, tuple) or address[0] not in {"127.0.0.1", "localhost", "::1"}:
                outbound.append(address)
                raise AssertionError(f"connector attempted outbound network access: {address}")
            return original_connect(sock, address)

        with patch.object(socket.socket, "connect", guarded_connect):
            self.ingest(BrowserHistoryConnector(history))
            self.ingest(EmailArchiveConnector(email))
            self.ingest(SocialExportConnector(social))
        self.assertEqual([], outbound)
        with self.database.connect(readonly=True) as connection:
            origins = connection.execute("SELECT DISTINCT network_origin FROM source_records").fetchall()
        self.assertEqual([0], [row[0] for row in origins])

    def test_random_malformed_social_files_fail_without_partial_evidence(self) -> None:
        for index in range(50):
            path = self.source / f"tweets-fuzz-{index}.json"
            path.write_bytes(os.urandom(128))
            with self.assertRaises(ValueError):
                self.ingest(SocialExportConnector(path))
        with self.database.connect(readonly=True) as connection:
            sources = connection.execute("SELECT COUNT(*) FROM source_records").fetchone()[0]
            failed = connection.execute("SELECT COUNT(*) FROM connector_runs WHERE status='failed'").fetchone()[0]
        self.assertEqual(0, sources)
        self.assertEqual(50, failed)

    def test_concurrent_duplicate_email_import_is_idempotent(self) -> None:
        email = self.make_email()

        def run_import(_):
            return asyncio.run(IngestionService(self.database, self.paths).ingest(EmailArchiveConnector(email)))

        with ThreadPoolExecutor(max_workers=4) as executor:
            summaries = list(executor.map(run_import, range(4)))
        self.assertEqual(1, sum(item.records_created for item in summaries))
        self.assertEqual(3, sum(item.records_skipped for item in summaries))
        with self.database.connect(readonly=True) as connection:
            self.assertEqual(1, connection.execute("SELECT COUNT(*) FROM source_records").fetchone()[0])
            self.assertEqual(1, connection.execute("SELECT COUNT(*) FROM observations").fetchone()[0])


if __name__ == "__main__":
    unittest.main()
