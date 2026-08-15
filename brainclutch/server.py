from __future__ import annotations

import asyncio
import json
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from urllib.parse import parse_qs, urlparse

from .database import BrainclutchDatabase
from .clutch_index import ClutchIndexService
from .graph_timeline import GraphRequest, GraphTimelineEngine, TimelineRequest
from .local_models import create_provider
from .plugins import builtin_catalog
from .search import LocalSearchEngine, SearchRequest

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})


class BrainclutchHTTPServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address: tuple[str, int], database: BrainclutchDatabase):
        host, _ = address
        if host not in LOOPBACK_HOSTS:
            raise ValueError("Brainclutch only binds to a loopback address")
        self.database = database
        self.search = LocalSearchEngine(database)
        self.graph_timeline = GraphTimelineEngine(database)
        self.clutch_index = ClutchIndexService(database)
        super().__init__(address, BrainclutchRequestHandler)


class BrainclutchRequestHandler(BaseHTTPRequestHandler):
    server: BrainclutchHTTPServer

    def log_message(self, format: str, *args: object) -> None:
        return

    def _json(self, payload: object, status: HTTPStatus = HTTPStatus.OK) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'none'")
        self.end_headers()
        self.wfile.write(body)

    def _asset(self, name: str, content_type: str) -> None:
        body = files("brainclutch.web").joinpath(name).read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'",
        )
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        request = urlparse(self.path)
        if request.path in ("/", "/index.html"):
            self._asset("index.html", "text/html; charset=utf-8")
            return
        if request.path in ("/search", "/search.html"):
            self._asset("search.html", "text/html; charset=utf-8")
            return
        if request.path in ("/graph", "/graph.html"):
            self._asset("graph.html", "text/html; charset=utf-8")
            return
        if request.path in ("/timeline", "/timeline.html"):
            self._asset("timeline.html", "text/html; charset=utf-8")
            return
        if request.path in ("/models", "/models.html"):
            self._asset("models.html", "text/html; charset=utf-8")
            return
        if request.path in ("/index", "/index.html"):
            self._asset("clutch-index.html", "text/html; charset=utf-8")
            return
        if request.path in ("/agent", "/agent.html"):
            self._asset("agent.html", "text/html; charset=utf-8")
            return
        if request.path in ("/plugins", "/plugins.html"):
            self._asset("plugins.html", "text/html; charset=utf-8")
            return
        if request.path == "/app.css":
            self._asset("app.css", "text/css; charset=utf-8")
            return
        if request.path == "/app.js":
            self._asset("app.js", "text/javascript; charset=utf-8")
            return
        if request.path == "/search.js":
            self._asset("search.js", "text/javascript; charset=utf-8")
            return
        if request.path == "/graph.js":
            self._asset("graph.js", "text/javascript; charset=utf-8")
            return
        if request.path == "/timeline.js":
            self._asset("timeline.js", "text/javascript; charset=utf-8")
            return
        if request.path == "/models.js":
            self._asset("models.js", "text/javascript; charset=utf-8")
            return
        if request.path == "/clutch-index.js":
            self._asset("clutch-index.js", "text/javascript; charset=utf-8")
            return
        if request.path == "/agent.js":
            self._asset("agent.js", "text/javascript; charset=utf-8")
            return
        if request.path == "/plugins.js":
            self._asset("plugins.js", "text/javascript; charset=utf-8")
            return
        if request.path == "/api/v1/health":
            self._json({"status": "ok", "service": "brainclutch", "local_only": True})
            return
        if request.path == "/api/v1/overview":
            self._json(
                {
                    "stats": self.server.database.stats(),
                    "privacy": self.server.database.privacy_snapshot(),
                    "recent": self.server.database.recent_activity(),
                }
            )
            return
        if request.path == "/api/v1/privacy":
            self._json(self.server.database.privacy_snapshot())
            return
        if request.path == "/api/v1/connectors":
            self._json({"connectors": self.server.database.connectors_snapshot()})
            return
        if request.path == "/api/v1/plugins":
            parameters = parse_qs(request.query)
            try:
                response = self.server.database.plugins_snapshot(
                    run_limit=int(parameters.get("run_limit", [25])[0]),
                    event_limit=int(parameters.get("event_limit", [50])[0]),
                )
                response["catalog"] = builtin_catalog(item["id"] for item in response["plugins"])
            except (ValueError, TypeError):
                self._json({"error": "invalid plugin status request"}, HTTPStatus.BAD_REQUEST)
                return
            self._json(response)
            return
        if request.path == "/api/v1/ai/status":
            snapshot = self.server.database.local_ai_snapshot()
            try:
                provider = create_provider(snapshot["provider"], snapshot["endpoint"], timeout=2.0)
                health = asyncio.run(provider.health_check())
                snapshot["available"] = True
                snapshot["models"] = list(health.models)
            except Exception as exc:
                snapshot["available"] = False
                snapshot["models"] = []
                snapshot["health_error"] = str(exc)
            self._json(snapshot)
            return
        if request.path == "/api/v1/clutch-index":
            parameters = parse_qs(request.query)
            try:
                response = self.server.clutch_index.snapshot(
                    category=parameters.get("category", [None])[0],
                    owner_scope=parameters.get("scope", [None])[0],
                    claim_status=parameters.get("status", [None])[0],
                    limit=int(parameters.get("limit", [200])[0]),
                )
            except (ValueError, TypeError):
                self._json({"error": "invalid Clutch Index request"}, HTTPStatus.BAD_REQUEST)
                return
            self._json(response)
            return
        if request.path == "/api/v1/clutch-index/evidence":
            entry_id = parse_qs(request.query).get("entry_id", [""])[0]
            evidence = self.server.clutch_index.evidence(entry_id) if entry_id else None
            if evidence is None:
                self._json({"error": "Clutch Index evidence not found"}, HTTPStatus.NOT_FOUND)
                return
            self._json(evidence)
            return
        if request.path == "/api/v1/agent/runs":
            parameters = parse_qs(request.query)
            try:
                response = self.server.database.agent_runs_snapshot(limit=int(parameters.get("limit", [25])[0]))
            except (ValueError, TypeError):
                self._json({"error": "invalid agent history request"}, HTTPStatus.BAD_REQUEST)
                return
            self._json(response)
            return
        if request.path == "/api/v1/agent/run":
            run_id = parse_qs(request.query).get("run_id", [""])[0]
            response = self.server.database.agent_run_detail(run_id) if run_id else None
            if response is None:
                self._json({"error": "agent run not found"}, HTTPStatus.NOT_FOUND)
                return
            self._json(response)
            return
        if request.path == "/api/v1/search":
            parameters = parse_qs(request.query)
            try:
                date_from = parameters.get("from", [None])[0]
                date_to = parameters.get("to", [None])[0]
                if date_from and len(date_from) == 10:
                    date_from = f"{date_from}T00:00:00+00:00"
                if date_to and len(date_to) == 10:
                    date_to = f"{date_to}T23:59:59.999999+00:00"
                response = self.server.search.search(
                    SearchRequest(
                        query=parameters.get("q", [""])[0],
                        mode=parameters.get("mode", ["full_text"])[0],
                        memory_types=tuple(parameters.get("type", [])),
                        connector_id=parameters.get("connector", [None])[0],
                        source_type=parameters.get("source_type", [None])[0],
                        source=parameters.get("source", [None])[0],
                        date_from=date_from,
                        date_to=date_to,
                        owner_scope=parameters.get("scope", [None])[0],
                        claim_status=parameters.get("status", [None])[0],
                        entity=parameters.get("entity", [None])[0],
                        project=parameters.get("project", [None])[0],
                        min_confidence=float(parameters["confidence"][0]) if parameters.get("confidence") else None,
                        limit=int(parameters.get("limit", [25])[0]),
                        offset=int(parameters.get("offset", [0])[0]),
                    )
                )
            except (ValueError, TypeError):
                self._json({"error": "invalid search request"}, HTTPStatus.BAD_REQUEST)
                return
            self._json(
                {
                    "query": response.query,
                    "mode": response.mode,
                    "total": response.total,
                    "limit": response.limit,
                    "offset": response.offset,
                    "results": response.results,
                }
            )
            return
        if request.path == "/api/v1/search/options":
            self._json(self.server.search.options())
            return
        if request.path == "/api/v1/search/evidence":
            source_record_id = parse_qs(request.query).get("source_record_id", [""])[0]
            evidence = self.server.search.evidence(source_record_id) if source_record_id else None
            if evidence is None:
                self._json({"error": "evidence not found"}, HTTPStatus.NOT_FOUND)
                return
            self._json(evidence)
            return
        if request.path == "/api/v1/graph":
            parameters = parse_qs(request.query)
            try:
                response = self.server.graph_timeline.graph(
                    GraphRequest(
                        center_id=parameters.get("center", [None])[0],
                        depth=int(parameters.get("depth", [1])[0]),
                        query=parameters.get("q", [None])[0],
                        entity_type=parameters.get("entity_type", [None])[0],
                        connector_id=parameters.get("connector", [None])[0],
                        date_from=_date_boundary(parameters.get("from", [None])[0], end=False),
                        date_to=_date_boundary(parameters.get("to", [None])[0], end=True),
                        min_confidence=float(parameters.get("confidence", [0])[0]),
                        include_inferred=_boolean(parameters.get("include_inferred", ["true"])[0]),
                        confirmed_only=_boolean(parameters.get("confirmed_only", ["false"])[0]),
                        limit=int(parameters.get("limit", [60])[0]),
                    )
                )
            except (ValueError, TypeError):
                self._json({"error": "invalid graph request"}, HTTPStatus.BAD_REQUEST)
                return
            self._json({"center_id": response.center_id, "nodes": response.nodes, "edges": response.edges, "truncated": response.truncated})
            return
        if request.path == "/api/v1/graph/options":
            self._json(self.server.graph_timeline.graph_options())
            return
        if request.path == "/api/v1/graph/edge-evidence":
            edge_id = parse_qs(request.query).get("edge_id", [""])[0]
            evidence = self.server.graph_timeline.edge_evidence(edge_id) if edge_id else None
            if evidence is None:
                self._json({"error": "edge evidence not found"}, HTTPStatus.NOT_FOUND)
                return
            self._json(evidence)
            return
        if request.path == "/api/v1/timeline":
            parameters = parse_qs(request.query)
            try:
                response = self.server.graph_timeline.timeline(
                    TimelineRequest(
                        granularity=parameters.get("granularity", ["month"])[0],
                        connector_id=parameters.get("connector", [None])[0],
                        source_type=parameters.get("source_type", [None])[0],
                        date_from=_date_boundary(parameters.get("from", [None])[0], end=False),
                        date_to=_date_boundary(parameters.get("to", [None])[0], end=True),
                        project=parameters.get("project", [None])[0],
                        topic=parameters.get("topic", [None])[0],
                        entity=parameters.get("entity", [None])[0],
                        query=parameters.get("q", [None])[0],
                        limit=int(parameters.get("limit", [200])[0]),
                        offset=int(parameters.get("offset", [0])[0]),
                    )
                )
            except (ValueError, TypeError):
                self._json({"error": "invalid timeline request"}, HTTPStatus.BAD_REQUEST)
                return
            self._json(response)
            return
        if request.path == "/api/v1/timeline/options":
            self._json(self.server.graph_timeline.timeline_options())
            return
        self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        self._json(
            {"error": "read-only API: mutation methods are not exposed"},
            HTTPStatus.METHOD_NOT_ALLOWED,
        )

    do_PUT = do_POST
    do_PATCH = do_POST
    do_DELETE = do_POST


def create_server(database: BrainclutchDatabase, host: str = "127.0.0.1", port: int = 7419) -> BrainclutchHTTPServer:
    return BrainclutchHTTPServer((host, port), database)


def _boolean(value: str) -> bool:
    normalized = value.lower()
    if normalized not in {"true", "false", "1", "0"}:
        raise ValueError("invalid boolean")
    return normalized in {"true", "1"}


def _date_boundary(value: str | None, *, end: bool) -> str | None:
    if value and len(value) == 10:
        return f"{value}T{'23:59:59.999999' if end else '00:00:00'}+00:00"
    return value
