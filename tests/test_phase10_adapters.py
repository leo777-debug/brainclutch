from __future__ import annotations

import json
import tempfile
import unittest
import urllib.error
from email.message import Message
from pathlib import Path
from unittest.mock import patch

from brainclutch.database import BrainclutchDatabase
from brainclutch.paths import BrainclutchPaths
from brainclutch.plugin_adapters import github_common, github_profile, github_repository
from brainclutch.plugin_worker import ADAPTER_REGISTRY
from brainclutch.plugins import PluginEvidenceNormalizer, PluginSandbox, PluginService, builtin_catalog, builtin_manifests


def profile_response() -> dict[str, object]:
    return {
        "login": "octocat",
        "id": 1,
        "type": "User",
        "name": "The Octocat",
        "bio": "Public test profile",
        "company": "GitHub",
        "location": "San Francisco",
        "public_repos": 8,
        "public_gists": 8,
        "followers": 16000,
        "following": 9,
        "created_at": "2011-01-25T18:44:36Z",
        "updated_at": "2026-01-01T00:00:00Z",
    }


def repository_response() -> dict[str, object]:
    return {
        "id": 1296269,
        "name": "Hello-World",
        "full_name": "octocat/Hello-World",
        "owner": {"login": "octocat"},
        "private": False,
        "visibility": "public",
        "description": "A public example repository",
        "language": "Python",
        "topics": ["example", "hello-world"],
        "license": {"spdx_id": "MIT"},
        "default_branch": "main",
        "fork": False,
        "archived": False,
        "stargazers_count": 80,
        "forks_count": 9,
        "open_issues_count": 1,
        "subscribers_count": 12,
        "created_at": "2011-01-26T19:01:12Z",
        "updated_at": "2026-01-02T00:00:00Z",
        "pushed_at": "2026-01-01T00:00:00Z",
    }


class _Response:
    def __init__(self, body: bytes, *, status: int = 200, content_type: str = "application/json"):
        self.body = body
        self.status = status
        self.headers = Message()
        self.headers["Content-Type"] = content_type

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, limit: int) -> bytes:
        return self.body[:limit]


class Phase10TestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.paths = BrainclutchPaths.from_root(Path(self.temporary.name) / "data").ensure()
        self.database = BrainclutchDatabase(self.paths.database)
        self.database.migrate()

    def tearDown(self) -> None:
        self.temporary.cleanup()


class BuiltinCatalogTests(Phase10TestCase):
    def test_catalog_and_code_allowlist_match_exactly(self) -> None:
        manifests = builtin_manifests()
        self.assertEqual(
            {"github-public-profile-v1", "github-public-repository-v1"},
            set(ADAPTER_REGISTRY),
        )
        self.assertEqual(set(ADAPTER_REGISTRY), {manifest.adapter_id for manifest in manifests})
        self.assertEqual(
            {"github-public-profile", "github-public-repository"},
            {manifest.id for manifest in manifests},
        )
        self.assertTrue(all(manifest.network_required for manifest in manifests))
        self.assertTrue(all(manifest.destinations == ("api.github.com",) for manifest in manifests))
        self.assertTrue(all(not manifest.secrets for manifest in manifests))
        self.assertTrue(all(not item["installed"] for item in builtin_catalog()))

    def test_builtin_install_is_disabled_and_unknown_ids_fail_closed(self) -> None:
        service = PluginService(self.database, self.paths)
        result = service.install_builtin("github-public-profile")
        self.assertTrue(result["installed"])
        self.assertEqual(0, result["plugin"]["enabled"])
        self.assertIsNone(result["plugin"]["permission_event"])
        catalog = service.catalog()
        installed = {item["id"]: item["installed"] for item in catalog}
        self.assertTrue(installed["github-public-profile"])
        self.assertFalse(installed["github-public-repository"])
        with self.assertRaisesRegex(ValueError, "reviewed catalog"):
            service.install_builtin("sherlock")

    def test_every_permission_gate_still_precedes_builtin_execution(self) -> None:
        calls: list[str] = []

        def runner(manifest, inputs, secrets):
            calls.append(inputs["username"])
            with patch.object(github_profile, "get_json", return_value=profile_response()):
                return github_profile.run(inputs, secrets)

        service = PluginService(self.database, self.paths, runner=runner)
        service.install_builtin("github-public-profile")
        with self.assertRaisesRegex(PermissionError, "disabled"):
            service.run("github-public-profile", {"username": "octocat"})
        service.grant("github-public-profile", allow_network=True)
        service.enable("github-public-profile", True)
        with self.assertRaisesRegex(PermissionError, "Offline Mode"):
            service.run("github-public-profile", {"username": "octocat"})
        self.assertEqual([], calls)

    def test_reviewed_adapter_imports_inside_isolated_worker_without_contacting_network(self) -> None:
        manifest = next(item for item in builtin_manifests() if item.id == "github-public-profile")
        with self.assertRaisesRegex(RuntimeError, "GitHub username is invalid"):
            PluginSandbox(self.paths).run(manifest, {"username": "../blocked"}, {})


class GitHubAdapterTests(Phase10TestCase):
    def test_profile_adapter_emits_normalized_public_account_evidence(self) -> None:
        manifest = next(item for item in builtin_manifests() if item.id == "github-public-profile")
        with patch.object(github_profile, "get_json", return_value=profile_response()) as request:
            payload = github_profile.run({"username": "octocat"}, {})
        request.assert_called_once_with("/users/octocat")
        items = PluginEvidenceNormalizer.validate(payload, manifest)
        self.assertEqual("https://api.github.com/users/octocat", items[0]["source_uri"])
        self.assertEqual("github:octocat", items[0]["entities"][0]["name"])
        self.assertEqual("ON_SERVICE", items[0]["edges"][0]["relationship"])
        self.assertNotIn("email", items[0]["metadata"])

    def test_repository_adapter_emits_repository_owner_provenance(self) -> None:
        manifest = next(item for item in builtin_manifests() if item.id == "github-public-repository")
        with patch.object(github_repository, "get_json", return_value=repository_response()) as request:
            payload = github_repository.run({"owner": "octocat", "repository": "Hello-World"}, {})
        request.assert_called_once_with("/repos/octocat/Hello-World")
        items = PluginEvidenceNormalizer.validate(payload, manifest)
        self.assertEqual("github:octocat/Hello-World", items[0]["entities"][0]["name"])
        self.assertEqual({"OWNED_BY", "HOSTED_ON"}, {edge["relationship"] for edge in items[0]["edges"]})
        self.assertEqual("MIT", items[0]["metadata"]["license_spdx"])

    def test_adapters_reject_unsafe_inputs_secrets_and_private_results_before_normalization(self) -> None:
        with self.assertRaisesRegex(ValueError, "username"):
            github_profile.run({"username": "../octocat"}, {})
        with self.assertRaisesRegex(PermissionError, "no secrets"):
            github_profile.run({"username": "octocat"}, {"token": "hidden"})
        with self.assertRaisesRegex(ValueError, "repository name"):
            github_repository.run({"owner": "octocat", "repository": "../secret"}, {})
        private = repository_response()
        private["private"] = True
        private["visibility"] = "private"
        with patch.object(github_repository, "get_json", return_value=private):
            with self.assertRaisesRegex(PermissionError, "only public"):
                github_repository.run({"owner": "octocat", "repository": "Hello-World"}, {})

    def test_successful_builtin_run_stores_public_evidence_and_value_free_audit(self) -> None:
        def runner(manifest, inputs, secrets):
            with patch.object(github_profile, "get_json", return_value=profile_response()):
                return github_profile.run(inputs, secrets)

        service = PluginService(self.database, self.paths, runner=runner)
        service.install_builtin("github-public-profile")
        service.grant("github-public-profile", allow_network=True)
        service.enable("github-public-profile", True)
        self.database.set_network_mode("research")
        result = service.run("github-public-profile", {"username": "octocat"})
        self.assertEqual(1, result["records_created"])
        self.assertEqual(2, result["entities_created"])
        self.assertEqual(1, result["edges_created"])
        with self.database.connect(readonly=True) as connection:
            source = connection.execute(
                "SELECT owner_scope, network_origin, source_uri FROM source_records "
                "WHERE connector_id='plugin-github-public-profile'"
            ).fetchone()
            entity_properties = connection.execute(
                "SELECT properties FROM entities WHERE type='Account' AND canonical_name='github:octocat' "
                "AND json_extract(properties, '$.plugin_id')='github-public-profile'"
            ).fetchone()["properties"]
        self.assertEqual(("public", 1, "https://api.github.com/users/octocat"), tuple(source))
        self.assertTrue(json.loads(entity_properties)["identity_unconfirmed"])
        snapshot = service.snapshot()
        audit = json.dumps({"runs": snapshot["runs"], "events": snapshot["network_events"]})
        self.assertNotIn("octocat", audit)
        event = snapshot["network_events"][0]
        self.assertEqual("github-public-profile", event["plugin_id"])
        self.assertEqual("api.github.com", event["destination"])
        self.assertTrue(event["occurred_at"])
        self.assertIn("public REST API", event["purpose"])
        self.assertEqual("username", event["input_category"])
        self.assertEqual(["username"], event["data_sent"]["fields"])
        self.assertFalse(event["data_sent"]["values_logged"])


class GitHubHTTPBoundaryTests(unittest.TestCase):
    def test_client_uses_read_only_headers_and_parses_bounded_json(self) -> None:
        response = _Response(json.dumps({"id": 1}).encode())
        opener = unittest.mock.Mock()
        opener.open.return_value = response
        with patch("brainclutch.plugin_adapters.github_common.urllib.request.build_opener", return_value=opener) as build:
            payload = github_common.get_json("/users/octocat")
        self.assertEqual({"id": 1}, payload)
        request = opener.open.call_args.args[0]
        self.assertEqual("GET", request.get_method())
        self.assertEqual("https://api.github.com/users/octocat", request.full_url)
        headers = {key.lower(): value for key, value in request.header_items()}
        self.assertEqual("application/vnd.github+json", headers["accept"])
        self.assertIn("Brainclutch", headers["user-agent"])
        self.assertEqual("2022-11-28", headers["x-github-api-version"])
        self.assertNotIn("authorization", headers)
        proxy = next(handler for handler in build.call_args.args if isinstance(handler, urllib.request.ProxyHandler))
        self.assertEqual({}, proxy.proxies)
        self.assertTrue(any(isinstance(handler, github_common._NoRedirect) for handler in build.call_args.args))

    def test_client_refuses_redirects_oversize_and_non_json(self) -> None:
        headers = Message()
        redirect = urllib.error.HTTPError("https://api.github.com/users/a", 302, "Found", headers, None)
        opener = unittest.mock.Mock()
        opener.open.side_effect = redirect
        with patch("brainclutch.plugin_adapters.github_common.urllib.request.build_opener", return_value=opener):
            with self.assertRaisesRegex(RuntimeError, "redirect"):
                github_common.get_json("/users/a")

        oversized = _Response(b"{" + b" " * github_common.MAX_RESPONSE_BYTES + b"}")
        opener.open.side_effect = None
        opener.open.return_value = oversized
        with patch("brainclutch.plugin_adapters.github_common.urllib.request.build_opener", return_value=opener):
            with self.assertRaisesRegex(RuntimeError, "exceeds"):
                github_common.get_json("/users/a")

        opener.open.return_value = _Response(b"<html></html>", content_type="text/html")
        with patch("brainclutch.plugin_adapters.github_common.urllib.request.build_opener", return_value=opener):
            with self.assertRaisesRegex(RuntimeError, "non-JSON"):
                github_common.get_json("/users/a")

    def test_client_rejects_dynamic_urls_and_redirect_handler_never_follows(self) -> None:
        with self.assertRaisesRegex(ValueError, "path"):
            github_common.get_json("https://attacker.example/")
        handler = github_common._NoRedirect()
        self.assertIsNone(handler.redirect_request(None, None, 302, "Found", {}, "https://attacker.example"))


if __name__ == "__main__":
    unittest.main()
