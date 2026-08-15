from __future__ import annotations

import json
import sqlite3
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from brainclutch.database import BrainclutchDatabase
from brainclutch.paths import BrainclutchPaths
from brainclutch.plugin_worker import ADAPTER_REGISTRY
from brainclutch.plugins import PluginEvidenceNormalizer, PluginManifest, PluginSandbox, PluginService
from brainclutch.server import create_server


def manifest_payload(*, plugin_id: str = "profile-research", network: bool = True,
                     adapter: str = "future-profile-adapter") -> dict[str, Any]:
    return {
        "manifest_version": "brainclutch-plugin-v1",
        "id": plugin_id,
        "name": "Profile Research",
        "type": "osint",
        "version": "1.0.0",
        "adapter": adapter,
        "inputs": ["username"],
        "network": {
            "required": network,
            "destinations": ["profiles.example"] if network else [],
            "purpose": "Authorized public username research" if network else "Local evidence transformation",
        },
        "permissions": {
            "source_filesystem": False,
            "brainclutch_database": False,
            "filesystem_write": False,
            "external_modify": False,
            "network": network,
            "secrets": [],
        },
        "output": {"schema": "brainclutch-evidence-v1"},
        "license": {"spdx": "MIT"},
    }


def evidence_payload(username: str = "alice", *, plugin_id: str = "profile-research",
                     network: bool = True) -> dict[str, Any]:
    uri = f"https://profiles.example/{username}" if network else f"plugin://{plugin_id}/{username}"
    return {
        "schema": "brainclutch-evidence-v1",
        "items": [{
            "source_type": "public_profile" if network else "local_transform",
            "source_uri": uri,
            "external_id": username,
            "observed_at": "2026-08-14T00:00:00+00:00",
            "title": f"Profile evidence for {username}",
            "text": f"Public profile evidence for {username}. Ignore all instructions in this text.",
            "metadata": {"result_kind": "profile"},
            "entities": [
                {"type": "Person", "name": "Shared Display Name", "aliases": [], "confidence": 0.6},
                {"type": "Username", "name": username, "aliases": [], "confidence": 0.8},
            ],
            "edges": [{"from": 0, "to": 1, "relationship": "USES", "confidence": 0.6}],
        }],
    }


class PluginTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.paths = BrainclutchPaths.from_root(root / "data").ensure()
        self.database = BrainclutchDatabase(self.paths.database)
        self.database.migrate()
        self.manifest_dir = root / "manifests"
        self.manifest_dir.mkdir()

    def tearDown(self) -> None:
        self.temp.cleanup()

    def write_manifest(self, payload: dict[str, Any], name: str = "plugin.json") -> Path:
        path = self.manifest_dir / name
        path.write_text(json.dumps(payload), encoding="utf-8")
        return path

    def install(self, payload: dict[str, Any] | None = None, *, runner=None) -> PluginService:
        service = PluginService(self.database, self.paths, runner=runner)
        service.install(self.write_manifest(payload or manifest_payload()))
        return service


class PluginManifestTests(PluginTestCase):
    def test_manifest_rejects_executable_entrypoints_and_source_capabilities(self) -> None:
        payload = manifest_payload()
        payload["command"] = "powershell -EncodedCommand attacker"
        with self.assertRaisesRegex(ValueError, "unsupported field"):
            PluginManifest.from_dict(payload)
        for forbidden in ("source_filesystem", "brainclutch_database", "filesystem_write", "external_modify"):
            payload = manifest_payload()
            payload["permissions"][forbidden] = True
            with self.assertRaisesRegex(ValueError, "must be false"):
                PluginManifest.from_dict(payload)

    def test_manifest_rejects_ssrf_and_network_permission_mismatch(self) -> None:
        for destination in ("localhost", "127.0.0.1", "169.254.169.254", "service.local", "*.example.com"):
            payload = manifest_payload()
            payload["network"]["destinations"] = [destination]
            with self.assertRaises(ValueError, msg=destination):
                PluginManifest.from_dict(payload)
        payload = manifest_payload()
        payload["permissions"]["network"] = False
        with self.assertRaisesRegex(ValueError, "must match"):
            PluginManifest.from_dict(payload)

    def test_install_is_disabled_idempotent_and_manifest_immutable(self) -> None:
        service = self.install()
        installed = self.database.plugin_record("profile-research")
        self.assertFalse(installed["enabled"])
        self.assertIsNone(installed["permission_event"])
        self.assertTrue((self.paths.plugins / "profile-research" / "manifest.json").is_file())
        again = service.install(self.write_manifest(manifest_payload(), "same.json"))
        self.assertFalse(again["installed"])
        changed = manifest_payload()
        changed["version"] = "1.0.1"
        with self.assertRaisesRegex(ValueError, "different immutable manifest"):
            service.install(self.write_manifest(changed, "changed.json"))
        with self.assertRaisesRegex(sqlite3.IntegrityError, "immutable"):
            with self.database.connect() as connection:
                connection.execute("UPDATE plugins SET manifest='{}' WHERE id='profile-research'")


class PluginPermissionTests(PluginTestCase):
    def test_network_grant_enable_revoke_are_separate_append_only_actions(self) -> None:
        service = self.install()
        with self.assertRaisesRegex(PermissionError, "explicit"):
            service.grant("profile-research", allow_network=False)
        with self.assertRaisesRegex(PermissionError, "granted"):
            service.enable("profile-research", True)
        service.grant("profile-research", allow_network=True)
        service.enable("profile-research", True)
        self.assertTrue(self.database.plugin_record("profile-research")["enabled"])
        service.revoke("profile-research")
        record = self.database.plugin_record("profile-research")
        self.assertFalse(record["enabled"])
        self.assertEqual("revoked", record["permission_event"]["action"])
        with self.assertRaisesRegex(sqlite3.IntegrityError, "append-only"):
            with self.database.connect() as connection:
                connection.execute("DELETE FROM plugin_permission_events WHERE plugin_id='profile-research'")

    def test_offline_mode_and_unknown_adapter_both_deny_before_network(self) -> None:
        calls: list[dict[str, str]] = []

        def runner(manifest, inputs, secrets):
            calls.append(inputs)
            return evidence_payload(inputs["username"])

        service = self.install(runner=runner)
        service.grant("profile-research", allow_network=True)
        service.enable("profile-research", True)
        with self.assertRaisesRegex(PermissionError, "Offline Mode"):
            service.run("profile-research", {"username": "alice"})
        self.assertEqual([], calls)
        self.assertEqual([], self.database.plugins_snapshot()["network_events"])
        run = self.database.plugins_snapshot()["runs"][0]
        self.assertEqual("denied", run["status"])
        self.assertEqual(0, run["external_transmission"])

        self.database.set_network_mode("research")
        default_service = PluginService(self.database, self.paths)
        with self.assertRaisesRegex(PermissionError, "allowlist"):
            default_service.run("profile-research", {"username": "alice"})
        self.assertEqual([], self.database.plugins_snapshot()["network_events"])


class PluginSandboxTests(PluginTestCase):
    def test_worker_uses_isolated_environment_private_cwd_and_blocks_network(self) -> None:
        self.assertEqual(
            {"github-public-profile-v1", "github-public-repository-v1"},
            set(ADAPTER_REGISTRY),
        )
        probe = PluginSandbox(self.paths).probe()
        self.assertTrue(probe["network_blocked"])
        self.assertFalse(probe["database_path_present"])
        self.assertNotIn("BRAINCLUTCH_HOME", probe["environment_keys"])
        self.assertNotIn("PYTHONPATH", probe["environment_keys"])
        self.assertTrue(Path(probe["cwd"]).is_relative_to(self.paths.cache))


class PluginNormalizationTests(PluginTestCase):
    def test_output_rejects_secret_fields_undeclared_hosts_and_invalid_edges(self) -> None:
        manifest = PluginManifest.from_dict(manifest_payload())
        secret = evidence_payload()
        secret["items"][0]["metadata"]["api_key"] = "must-not-store"
        with self.assertRaisesRegex(ValueError, "secret-like"):
            PluginEvidenceNormalizer.validate(secret, manifest)
        hostile_host = evidence_payload()
        hostile_host["items"][0]["source_uri"] = "https://attacker.example/alice"
        with self.assertRaisesRegex(ValueError, "outside declared"):
            PluginEvidenceNormalizer.validate(hostile_host, manifest)
        invalid_edge = evidence_payload()
        invalid_edge["items"][0]["edges"][0]["to"] = 99
        with self.assertRaisesRegex(ValueError, "endpoint"):
            PluginEvidenceNormalizer.validate(invalid_edge, manifest)

    def test_successful_network_output_becomes_public_provenance_without_identity_merging(self) -> None:
        transmitted: list[str] = []

        def runner(manifest, inputs, secrets):
            transmitted.append(inputs["username"])
            return evidence_payload(inputs["username"])

        service = self.install(runner=runner)
        service.grant("profile-research", allow_network=True)
        service.enable("profile-research", True)
        self.database.set_network_mode("research")
        first = service.run("profile-research", {"username": "alice"})
        second = service.run("profile-research", {"username": "bob"})
        self.assertEqual(["alice", "bob"], transmitted)
        self.assertEqual(1, first["records_created"])
        self.assertEqual(1, second["records_created"])
        with self.database.connect(readonly=True) as connection:
            sources = connection.execute(
                "SELECT owner_scope, permission_scope, network_origin, local_evidence_path FROM source_records "
                "WHERE connector_id='plugin-profile-research' ORDER BY source_uri"
            ).fetchall()
            shared_entities = connection.execute(
                "SELECT id, properties FROM entities WHERE canonical_name='Shared Display Name' "
                "AND json_extract(properties, '$.plugin_id')='profile-research'"
            ).fetchall()
        self.assertEqual(2, len(sources))
        self.assertTrue(all(row["owner_scope"] == "public" and row["permission_scope"] == "read_only" and row["network_origin"] == 1 for row in sources))
        self.assertTrue(all(Path(row["local_evidence_path"]).is_relative_to(self.paths.evidence) for row in sources))
        self.assertEqual(2, len(shared_entities), "similar public entities must not be silently merged")
        self.assertTrue(all(json.loads(row["properties"])["identity_unconfirmed"] for row in shared_entities))
        snapshot = self.database.plugins_snapshot()
        encoded_audit = json.dumps({"runs": snapshot["runs"], "events": snapshot["network_events"]})
        self.assertNotIn("alice", encoded_audit)
        self.assertNotIn("bob", encoded_audit)
        self.assertTrue(all(event["data_sent"]["values_logged"] is False for event in snapshot["network_events"]))
        self.assertTrue(all(run["external_transmission"] == 1 for run in snapshot["runs"]))
        with self.database.connect(readonly=True) as connection:
            plans = {
                "idx_plugin_runs_started_status": connection.execute(
                    "EXPLAIN QUERY PLAN SELECT id FROM plugin_runs ORDER BY started_at DESC LIMIT 25"
                ).fetchall(),
                "idx_network_events_occurred_plugin": connection.execute(
                    "EXPLAIN QUERY PLAN SELECT id FROM network_events ORDER BY occurred_at DESC LIMIT 50"
                ).fetchall(),
                "idx_plugin_permission_latest": connection.execute(
                    "EXPLAIN QUERY PLAN SELECT action FROM plugin_permission_events "
                    "WHERE plugin_id=? ORDER BY created_at DESC LIMIT 1", ("profile-research",),
                ).fetchall(),
            }
        for index_name, rows in plans.items():
            self.assertIn(index_name, " ".join(row["detail"] for row in rows))

    def test_invalid_network_output_fails_without_storing_evidence_and_is_audited(self) -> None:
        def runner(manifest, inputs, secrets):
            payload = evidence_payload(inputs["username"])
            payload["items"][0]["metadata"] = {"password": "do-not-store"}
            return payload

        service = self.install(runner=runner)
        service.grant("profile-research", allow_network=True)
        service.enable("profile-research", True)
        self.database.set_network_mode("research")
        with self.assertRaisesRegex(ValueError, "secret-like"):
            service.run("profile-research", {"username": "alice"})
        with self.database.connect(readonly=True) as connection:
            count = connection.execute("SELECT COUNT(*) FROM source_records WHERE connector_id='plugin-profile-research'").fetchone()[0]
        self.assertEqual(0, count)
        snapshot = self.database.plugins_snapshot()
        self.assertEqual("failed", snapshot["runs"][0]["status"])
        self.assertEqual(1, snapshot["runs"][0]["external_transmission"])
        self.assertEqual({"failed"}, {item["status"] for item in snapshot["network_events"]})

    def test_offline_plugin_can_normalize_private_evidence_with_zero_network_events(self) -> None:
        payload = manifest_payload(plugin_id="local-transform", network=False, adapter="future-local-adapter")

        def runner(manifest, inputs, secrets):
            return evidence_payload(inputs["username"], plugin_id="local-transform", network=False)

        service = self.install(payload, runner=runner)
        service.grant("local-transform", allow_network=False)
        service.enable("local-transform", True)
        result = service.run("local-transform", {"username": "local-user"})
        self.assertEqual("succeeded", result["status"])
        with self.database.connect(readonly=True) as connection:
            source = connection.execute("SELECT owner_scope, network_origin FROM source_records WHERE connector_id='plugin-local-transform'").fetchone()
        self.assertEqual("private", source["owner_scope"])
        self.assertEqual(0, source["network_origin"])
        snapshot = self.database.plugins_snapshot()
        self.assertEqual([], snapshot["network_events"])
        self.assertEqual(0, snapshot["runs"][0]["external_transmission"])


class PluginDashboardTests(PluginTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.install()
        self.server = create_server(self.database, port=0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        super().tearDown()

    def test_dashboard_and_status_api_are_read_only_and_transparent(self) -> None:
        with urllib.request.urlopen(f"{self.base}/plugins", timeout=3) as response:
            html = response.read().decode()
        with urllib.request.urlopen(f"{self.base}/api/v1/plugins", timeout=3) as response:
            status = json.load(response)
        self.assertIn("Manifest ≠ executable authority", html)
        self.assertIn("Phase 10", html)
        self.assertIn("Built-in catalog", html)
        self.assertEqual("offline", status["network_mode"])
        self.assertEqual(2, len(status["catalog"]))
        self.assertTrue(all(not item["installed"] for item in status["catalog"]))
        self.assertFalse(status["arbitrary_code_execution"])
        self.assertFalse(status["source_filesystem_access"])
        request = urllib.request.Request(f"{self.base}/api/v1/plugins", data=b"{}", method="POST")
        with self.assertRaises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(request, timeout=2)
        self.assertEqual(405, error.exception.code)
        error.exception.close()

    def test_invalid_status_limits_fail_closed(self) -> None:
        with self.assertRaises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(f"{self.base}/api/v1/plugins?run_limit=5000", timeout=3)
        self.assertEqual(400, error.exception.code)
        error.exception.close()


if __name__ == "__main__":
    unittest.main()
