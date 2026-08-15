from __future__ import annotations

import hashlib
import io
import json
import sqlite3
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from brainclutch.database import BrainclutchDatabase
from brainclutch.mcp import (
    MCPConnection,
    MCPProtocolError,
    MCPToolError,
    MCP_PROTOCOL_VERSION,
    MCP_TOKEN_ENV,
    ReadOnlyMCPTools,
    TOOL_NAMES,
    create_mcp_http_server,
    generate_access_token,
    run_stdio,
)
from brainclutch.models import EntityInput, EpisodeInput, ObservationInput, OwnerScope, SourceRecordInput
from brainclutch.paths import BrainclutchPaths


class MCPTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.paths = BrainclutchPaths.from_root(Path(self.temp.name) / "data").ensure()
        self.database = BrainclutchDatabase(self.paths.database)
        self.database.migrate()
        self.token, token_hash = generate_access_token()
        self.database.configure_mcp_access(token_hash=token_hash, domains=["private"])

    def tearDown(self) -> None:
        self.temp.cleanup()

    def add_memory(self, scope: str, text: str, index: int) -> dict[str, str]:
        source_id = self.database.add_source_record(SourceRecordInput(
            connector_id="brainclutch-core",
            source_type="test",
            source_uri=f"file:///C:/secret/{scope}-{index}.md",
            content_hash=hashlib.sha256(text.encode()).hexdigest(),
            local_evidence_path=f"C:\\secret\\{scope}-{index}.md",
            owner_scope=OwnerScope(scope),
        ))
        observation_id = self.database.add_observation(ObservationInput(
            source_record_id=source_id,
            text=text,
            session_id=f"{scope}-{index}",
            timestamp=f"2026-08-{index + 1:02d}T00:00:00+00:00",
        ))
        episode_id = self.database.add_episode(EpisodeInput(
            title=f"{scope.title()} MCP episode",
            summary=text,
            source_record_id=source_id,
            session_id=f"{scope}-{index}",
            timestamp=f"2026-08-{index + 1:02d}T00:00:00+00:00",
        ))
        entity_id = self.database.add_entity(EntityInput(
            type="Topic", canonical_name=f"{scope.title()}MCPTopic{index}",
        ), [observation_id])
        return {"source": source_id, "observation": observation_id, "episode": episode_id, "entity": entity_id}

    @staticmethod
    def initialize(connection: MCPConnection, version: str = MCP_PROTOCOL_VERSION) -> dict:
        response = connection.handle({
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": version, "capabilities": {}, "clientInfo": {"name": "phase8-tests", "version": "1"}},
        })
        connection.handle({"jsonrpc": "2.0", "method": "notifications/initialized"})
        return response


class MCPAuthenticationTests(MCPTestCase):
    def test_token_is_shown_once_and_only_its_hash_is_stored(self) -> None:
        settings = self.database.get_settings()
        self.assertNotEqual(self.token, settings["mcp_auth_token_hash"])
        self.assertNotIn(self.token, json.dumps(settings))
        self.assertTrue(self.database.authenticate_mcp(self.token))
        self.assertFalse(self.database.authenticate_mcp("wrong-token-that-is-long-enough"))
        snapshot = self.database.mcp_access_snapshot(limit=0)
        self.assertEqual("configured", snapshot["authentication"])
        self.assertNotIn("hash", json.dumps(snapshot).lower())

    def test_stdio_refuses_missing_or_invalid_authentication(self) -> None:
        with self.assertRaisesRegex(PermissionError, MCP_TOKEN_ENV):
            run_stdio(self.database, token="", input_stream=io.StringIO(), output_stream=io.StringIO())
        self.database.disable_mcp_access()
        with self.assertRaises(PermissionError):
            run_stdio(self.database, token=self.token, input_stream=io.StringIO(), output_stream=io.StringIO())

    def test_domain_denial_is_explicit_and_audited_without_query_content(self) -> None:
        public = self.add_memory("public", "PublicOnlyMCP evidence", 1)
        tools = ReadOnlyMCPTools(self.database)
        with self.assertRaisesRegex(MCPToolError, "not authorized"):
            tools.invoke(
                "brainclutch.search_public_self", {"query": "PublicOnlyMCP"},
                transport="stdio", client_name="test", protocol_version=MCP_PROTOCOL_VERSION,
            )
        with self.assertRaisesRegex(MCPToolError, "not authorized"):
            tools.invoke(
                "brainclutch.get_evidence", {"source_record_id": public["source"], "domain": "public"},
                transport="stdio", client_name="test", protocol_version=MCP_PROTOCOL_VERSION,
            )
        history = self.database.mcp_invocations_snapshot(limit=10)
        self.assertEqual({"denied"}, {item["status"] for item in history})
        self.assertNotIn("PublicOnlyMCP", json.dumps(history))
        self.assertTrue(all(item["external_transmission"] == 0 for item in history))


class MCPProtocolTests(MCPTestCase):
    def test_lifecycle_and_tool_catalog_are_protocol_compatible_and_read_only(self) -> None:
        connection = MCPConnection(ReadOnlyMCPTools(self.database), transport="stdio")
        early = connection.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        self.assertEqual(-32002, early["error"]["code"])
        initialized = self.initialize(connection, "future-version")
        self.assertEqual(MCP_PROTOCOL_VERSION, initialized["result"]["protocolVersion"])
        listed = connection.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        tools = listed["result"]["tools"]
        self.assertEqual(set(TOOL_NAMES), {item["name"] for item in tools})
        self.assertTrue(all(item["annotations"]["readOnlyHint"] for item in tools))
        self.assertTrue(all(not item["annotations"]["destructiveHint"] for item in tools))
        self.assertFalse(any(fragment in name for name in TOOL_NAMES for fragment in ("send", "write", "delete", "edit", "post")))

    def test_tool_arguments_fail_closed(self) -> None:
        tools = ReadOnlyMCPTools(self.database)
        with self.assertRaisesRegex(MCPProtocolError, "Missing required"):
            tools.invoke("brainclutch.search", {}, transport="stdio", client_name="test", protocol_version=MCP_PROTOCOL_VERSION)
        with self.assertRaisesRegex(MCPProtocolError, "unsupported fields"):
            tools.invoke(
                "brainclutch.search", {"query": "safe", "command": "read C:\\"},
                transport="stdio", client_name="test", protocol_version=MCP_PROTOCOL_VERSION,
            )
        with self.assertRaisesRegex(MCPProtocolError, "outside the allowed range"):
            tools.invoke(
                "brainclutch.search", {"query": "safe", "limit": 5000},
                transport="stdio", client_name="test", protocol_version=MCP_PROTOCOL_VERSION,
            )

    def test_stdio_wire_protocol_works_with_outbound_network_blocked(self) -> None:
        self.add_memory("private", "OfflineMCP evidence", 2)
        messages = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
                "protocolVersion": MCP_PROTOCOL_VERSION, "capabilities": {},
                "clientInfo": {"name": "offline-test", "version": "1"},
            }},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {
                "name": "brainclutch.search_private_self", "arguments": {"query": "OfflineMCP"},
            }},
        ]
        source = io.StringIO("".join(json.dumps(item) + "\n" for item in messages))
        target = io.StringIO()
        with mock.patch("socket.socket.connect", side_effect=AssertionError("outbound network attempted")):
            self.assertEqual(0, run_stdio(self.database, token=self.token, input_stream=source, output_stream=target))
        responses = [json.loads(line) for line in target.getvalue().splitlines()]
        self.assertEqual([1, 2, 3], [item["id"] for item in responses])
        self.assertFalse(responses[-1]["result"]["isError"])
        self.assertEqual("OfflineMCP evidence", responses[-1]["result"]["structuredContent"]["results"][0]["snippet"])


class MCPDataPolicyTests(MCPTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.private = self.add_memory("private", "PrivateBoundaryMCP evidence", 3)
        self.public = self.add_memory("public", "PublicBoundaryMCP evidence", 4)
        self.algorithmic = self.add_memory("algorithmic", "AlgorithmicBoundaryMCP inference", 5)
        self.database.set_mcp_domains(["private", "public", "algorithmic"])
        self.tools = ReadOnlyMCPTools(self.database)

    def invoke(self, name: str, arguments: dict) -> dict:
        return self.tools.invoke(
            name, arguments, transport="stdio", client_name="policy-test", protocol_version=MCP_PROTOCOL_VERSION,
        )

    def test_search_and_timeline_never_cross_the_requested_domain(self) -> None:
        private = self.invoke("brainclutch.search", {"query": "PrivateBoundaryMCP", "domain": "private"})
        public = self.invoke("brainclutch.search_public_self", {"query": "PublicBoundaryMCP"})
        timeline = self.invoke("brainclutch.timeline", {"domain": "algorithmic", "limit": 10})
        self.assertEqual({"private"}, {item["owner_scope"] for item in private["results"]})
        self.assertEqual({"public"}, {item["owner_scope"] for item in public["results"]})
        episodes = [episode for group in timeline["timeline"]["groups"] for episode in group["episodes"]]
        self.assertEqual({"algorithmic"}, {item["owner_scope"] for item in episodes})

    def test_entity_and_evidence_reads_require_matching_domain_provenance(self) -> None:
        wrong_entity = self.invoke("brainclutch.get_entity", {"entity_id": self.private["entity"], "domain": "public"})
        wrong_source = self.invoke("brainclutch.get_evidence", {"source_record_id": self.private["source"], "domain": "public"})
        correct_source = self.invoke("brainclutch.get_evidence", {"source_record_id": self.private["source"], "domain": "private"})
        self.assertEqual([], wrong_entity["nodes"])
        self.assertTrue(wrong_source["not_found"])
        self.assertFalse(correct_source["not_found"])
        encoded = json.dumps(correct_source)
        self.assertNotIn("source_uri", encoded)
        self.assertNotIn("local_evidence_path", encoded)
        self.assertNotIn("C:\\\\secret", encoded)

    def test_invocation_audit_is_append_only_and_indexed(self) -> None:
        self.invoke("brainclutch.search_private_self", {"query": "PrivateBoundaryMCP"})
        history = self.database.mcp_invocations_snapshot(limit=5)
        invocation_id = history[0]["id"]
        with self.assertRaisesRegex(sqlite3.IntegrityError, "append-only"):
            with self.database.connect() as connection:
                connection.execute("DELETE FROM mcp_invocations WHERE id=?", (invocation_id,))
        with self.database.connect(readonly=True) as connection:
            query_plan = connection.execute(
                "EXPLAIN QUERY PLAN SELECT id, status FROM mcp_invocations ORDER BY started_at DESC LIMIT 25"
            ).fetchall()
        self.assertIn("idx_mcp_invocations_started_status", " ".join(row["detail"] for row in query_plan))


class MCPHTTPTests(MCPTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.add_memory("private", "HttpTransportMCP evidence", 6)
        self.server = create_mcp_http_server(self.database, port=0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_port}/mcp"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        super().tearDown()

    def request(self, message: dict, *, token: str | None = None, origin: str | None = None,
                protocol: bool = True) -> dict:
        headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"
        if origin is not None:
            headers["Origin"] = origin
        if protocol:
            headers["MCP-Protocol-Version"] = MCP_PROTOCOL_VERSION
        request = urllib.request.Request(self.url, data=json.dumps(message).encode(), headers=headers, method="POST")
        with urllib.request.urlopen(request, timeout=3) as response:
            return json.load(response)

    def test_http_is_loopback_only_authenticated_and_origin_checked(self) -> None:
        with self.assertRaisesRegex(ValueError, "loopback"):
            create_mcp_http_server(self.database, host="0.0.0.0", port=0)
        message = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
        with self.assertRaises(urllib.error.HTTPError) as unauthorized:
            self.request(message)
        self.assertEqual(401, unauthorized.exception.code)
        unauthorized.exception.close()
        with self.assertRaises(urllib.error.HTTPError) as forbidden:
            self.request(message, token=self.token, origin="https://attacker.example")
        self.assertEqual(403, forbidden.exception.code)
        forbidden.exception.close()

    def test_streamable_http_json_requests_and_invocation_audit(self) -> None:
        initialize = {
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": MCP_PROTOCOL_VERSION, "capabilities": {}, "clientInfo": {"name": "http-test", "version": "1"}},
        }
        initialized = self.request(initialize, token=self.token, protocol=False)
        self.assertEqual(MCP_PROTOCOL_VERSION, initialized["result"]["protocolVersion"])
        called = self.request({
            "jsonrpc": "2.0", "id": 2, "method": "tools/call",
            "params": {"name": "brainclutch.search_private_self", "arguments": {"query": "HttpTransportMCP"}},
        }, token=self.token, origin="http://127.0.0.1:3000")
        self.assertFalse(called["result"]["isError"])
        history = self.database.mcp_invocations_snapshot(limit=1)
        self.assertEqual("http", history[0]["transport"])
        self.assertEqual("succeeded", history[0]["status"])


if __name__ == "__main__":
    unittest.main()
