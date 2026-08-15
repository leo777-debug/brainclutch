from __future__ import annotations

import asyncio
import hashlib
import io
import ipaddress
import json
import socket
import tempfile
import threading
import unittest
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any
from unittest.mock import patch

from brainclutch.agent import ReadOnlyResearchAgent
from brainclutch.database import BrainclutchDatabase
from brainclutch.graph_timeline import GraphRequest, GraphTimelineEngine
from brainclutch.ingestion import IngestionService
from brainclutch.local_connectors import ChatGPTExportConnector, LocalFileConnector
from brainclutch.mcp import MCP_PROTOCOL_VERSION, generate_access_token, run_stdio
from brainclutch.paths import BrainclutchPaths
from brainclutch.reasoning import LocalSignalReasoner
from brainclutch.search import LocalSearchEngine, SearchRequest
from brainclutch.server import create_server


def tree_hashes(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file() and not path.is_symlink()
    }


def conversation(index: int) -> dict[str, Any]:
    identifier = f"offline-{index}"
    timestamp = 1_700_000_000 + index * 100
    return {
        "id": identifier,
        "title": f"Offline AI research {index}",
        "create_time": timestamp,
        "current_node": f"{identifier}-assistant",
        "mapping": {
            f"{identifier}-root": {"id": f"{identifier}-root", "parent": None, "message": None},
            f"{identifier}-user": {
                "id": f"{identifier}-user",
                "parent": f"{identifier}-root",
                "message": {
                    "id": f"{identifier}-question",
                    "author": {"role": "user"},
                    "create_time": timestamp,
                    "content": {"content_type": "text", "parts": ["How does Offline AI preserve private evidence?"]},
                },
            },
            f"{identifier}-assistant": {
                "id": f"{identifier}-assistant",
                "parent": f"{identifier}-user",
                "message": {
                    "id": f"{identifier}-answer",
                    "author": {"role": "assistant"},
                    "create_time": timestamp + 1,
                    "content": {"content_type": "text", "parts": ["Offline AI keeps indexed evidence on the local device."]},
                },
            },
        },
    }


class QueueProvider:
    name = "offline-acceptance-stub"
    endpoint = "in-process://acceptance"

    def __init__(self, observation_id: str):
        self.outputs = [
            {
                "action": "search_memory",
                "arguments": {"query": "Offline AI", "limit": 10},
                "reason": "Find the imported offline evidence.",
                "enough_evidence": False,
            },
            {
                "action": "compare_evidence",
                "arguments": {"observation_ids": [observation_id]},
                "reason": "Confirm the retrieved observation before answering.",
                "enough_evidence": True,
            },
            {
                "answer": "Offline AI recurs across the imported local evidence.",
                "uncertainty": "This acceptance answer uses only the supplied fixture evidence.",
                "outcome": "supported",
                "citations": [{
                    "observation_id": observation_id,
                    "claim": "The imported observation explicitly discusses Offline AI.",
                }],
                "contradictions": [],
            },
        ]

    async def generate(self, model: str, messages: list[dict[str, str]], schema: dict[str, Any] | None = None) -> str:
        if not self.outputs:
            raise AssertionError("offline acceptance provider received an unexpected request")
        return json.dumps(self.outputs.pop(0))


class OfflineSystemAcceptanceTests(unittest.TestCase):
    def test_complete_local_flow_works_with_outbound_network_blocked_and_sources_immutable(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            sources = root / "sources"
            exports = sources / "chatgpt"
            documents = sources / "documents"
            exports.mkdir(parents=True)
            documents.mkdir(parents=True)
            export_file = exports / "conversations.json"
            export_file.write_text(json.dumps([conversation(index) for index in range(3)]), encoding="utf-8")
            (documents / "architecture.md").write_text(
                "# Local architecture\n[[Offline AI]] uses [[SQLite]] for private memory and evidence.",
                encoding="utf-8",
            )
            (documents / "principles.txt").write_text(
                "Offline AI remains useful when every external network destination is unavailable.",
                encoding="utf-8",
            )
            before = tree_hashes(sources)

            paths = BrainclutchPaths.from_root(root / "brainclutch-data").ensure()
            database = BrainclutchDatabase(paths.database)
            database.migrate()
            server = create_server(database, port=0)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base_url = f"http://127.0.0.1:{server.server_port}"
            outbound_attempts: list[object] = []
            original_connect = socket.socket.connect

            def loopback_only(sock: socket.socket, address: object):
                host = address[0] if isinstance(address, tuple) and address else ""
                try:
                    allowed = ipaddress.ip_address(str(host)).is_loopback
                except ValueError:
                    allowed = str(host).lower().rstrip(".") == "localhost"
                if not allowed:
                    outbound_attempts.append(address)
                    raise AssertionError(f"outbound network attempted: {address!r}")
                return original_connect(sock, address)

            try:
                with patch.object(socket.socket, "connect", loopback_only):
                    with urllib.request.urlopen(f"{base_url}/api/v1/health", timeout=3) as response:
                        self.assertEqual("ok", json.load(response)["status"])

                    ingestion = IngestionService(database, paths)
                    chatgpt = asyncio.run(ingestion.ingest(ChatGPTExportConnector(export_file)))
                    local_files = asyncio.run(ingestion.ingest(LocalFileConnector(documents)))
                    self.assertEqual((3, 6), (chatgpt.records_created, chatgpt.observations_created))
                    self.assertEqual((2, 2), (local_files.records_created, local_files.observations_created))

                    graph = GraphTimelineEngine(database).graph(GraphRequest(limit=30))
                    self.assertGreaterEqual(len(graph.nodes), 2)
                    self.assertTrue(any(node["canonical_name"] == "Offline AI" for node in graph.nodes))
                    self.assertTrue(any(edge["relationship"] == "MENTIONS" for edge in graph.edges))

                    search = LocalSearchEngine(database).search(SearchRequest(query="Offline AI", limit=30))
                    self.assertGreaterEqual(search.total, 8)
                    observation = database.search_observations('"Offline AI"', limit=20)[0]

                    signal_id = LocalSignalReasoner(database).infer_recurring_interest("Offline AI")
                    self.assertIsNotNone(signal_id)

                    agent = ReadOnlyResearchAgent(database, QueueProvider(observation["id"]))
                    answer = asyncio.run(agent.ask("What recurring topic appears in my local evidence?", model="fixture-local"))
                    self.assertEqual("succeeded", answer["status"])
                    self.assertEqual([observation["id"]], [item["observation_id"] for item in answer["citations"]])

                    token, token_hash = generate_access_token()
                    database.configure_mcp_access(token_hash=token_hash, domains=["private"])
                    messages = [
                        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
                            "protocolVersion": MCP_PROTOCOL_VERSION,
                            "capabilities": {},
                            "clientInfo": {"name": "offline-acceptance", "version": "1"},
                        }},
                        {"jsonrpc": "2.0", "method": "notifications/initialized"},
                        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {
                            "name": "brainclutch.search_private_self",
                            "arguments": {"query": "Offline AI", "limit": 10},
                        }},
                    ]
                    mcp_input = io.StringIO("".join(json.dumps(message) + "\n" for message in messages))
                    mcp_output = io.StringIO()
                    self.assertEqual(0, run_stdio(database, token=token, input_stream=mcp_input, output_stream=mcp_output))
                    responses = [json.loads(line) for line in mcp_output.getvalue().splitlines()]
                    self.assertFalse(responses[-1]["result"]["isError"])
                    self.assertGreater(responses[-1]["result"]["structuredContent"]["total"], 0)

                    query = urllib.parse.urlencode({"q": "Offline AI", "limit": 10})
                    with urllib.request.urlopen(f"{base_url}/api/v1/search?{query}", timeout=3) as response:
                        self.assertGreater(json.load(response)["total"], 0)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=3)

            self.assertEqual([], outbound_attempts)
            self.assertEqual(before, tree_hashes(sources), "source files must be byte-for-byte unchanged")
            self.assertEqual([], database.plugins_snapshot()["network_events"])
            privacy = database.privacy_snapshot()
            self.assertEqual("offline", privacy["network_mode"])
            self.assertFalse(privacy["telemetry"])


if __name__ == "__main__":
    unittest.main()
