from __future__ import annotations

import argparse
import asyncio
import json
import webbrowser
from dataclasses import asdict
from pathlib import Path

from .database import BrainclutchDatabase
from .clutch_index import ClutchIndexService
from .agent import AgentPolicy, ReadOnlyResearchAgent
from .graph_timeline import GraphRequest, GraphTimelineEngine, TimelineRequest
from .ingestion import IngestionService, detect_connector
from .local_ai import LocalAIService
from .mcp import MCP_TOKEN_ENV, create_mcp_http_server, generate_access_token, run_stdio
from .paths import BrainclutchPaths, default_data_dir
from .plugins import PluginSandbox, PluginService
from .search import LocalSearchEngine, SearchRequest
from .server import create_server


def _paths(value: str | None) -> BrainclutchPaths:
    return BrainclutchPaths.from_root(Path(value) if value else default_data_dir()).ensure()


def _date_boundary(value: str | None, *, end: bool = False) -> str | None:
    if value and len(value) == 10:
        return f"{value}T{'23:59:59.999999' if end else '00:00:00'}+00:00"
    return value


def init_command(args: argparse.Namespace) -> int:
    paths = _paths(args.data_dir)
    BrainclutchDatabase(paths.database).migrate()
    print(json.dumps({"status": "initialized", "data_dir": str(paths.root), "database": str(paths.database)}, indent=2))
    return 0


def status_command(args: argparse.Namespace) -> int:
    paths = _paths(args.data_dir)
    database = BrainclutchDatabase(paths.database)
    database.migrate()
    print(json.dumps({"stats": database.stats(), "privacy": database.privacy_snapshot()}, indent=2))
    return 0


def serve_command(args: argparse.Namespace) -> int:
    paths = _paths(args.data_dir)
    database = BrainclutchDatabase(paths.database)
    database.migrate()
    server = create_server(database, host=args.host, port=args.port)
    host, port = server.server_address[:2]
    url = f"http://{host}:{port}"
    print(f"Brainclutch is running locally at {url}")
    print(f"Data stays in {paths.root}")
    if args.open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


def import_command(args: argparse.Namespace) -> int:
    paths = _paths(args.data_dir)
    database = BrainclutchDatabase(paths.database)
    database.migrate()
    connector = detect_connector(Path(args.source), args.connector)
    summary = asyncio.run(IngestionService(database, paths).ingest(connector))
    print(json.dumps(asdict(summary), indent=2))
    return 0


def search_command(args: argparse.Namespace) -> int:
    paths = _paths(args.data_dir)
    database = BrainclutchDatabase(paths.database)
    database.migrate()
    response = LocalSearchEngine(database).search(
        SearchRequest(
            query=args.query,
            mode=args.mode,
            memory_types=tuple(args.memory_type or ()),
            connector_id=args.connector,
            source_type=args.source_type,
            source=args.source,
            date_from=_date_boundary(args.date_from),
            date_to=_date_boundary(args.date_to, end=True),
            owner_scope=args.scope,
            claim_status=args.status,
            entity=args.entity,
            project=args.project,
            min_confidence=args.confidence,
            limit=args.limit,
            offset=args.offset,
        )
    )
    print(json.dumps(asdict(response), indent=2))
    return 0


def graph_command(args: argparse.Namespace) -> int:
    paths = _paths(args.data_dir)
    database = BrainclutchDatabase(paths.database)
    database.migrate()
    response = GraphTimelineEngine(database).graph(
        GraphRequest(
            center_id=args.center,
            depth=args.depth,
            query=args.query,
            entity_type=args.entity_type,
            connector_id=args.connector,
            date_from=_date_boundary(args.date_from),
            date_to=_date_boundary(args.date_to, end=True),
            min_confidence=args.confidence,
            include_inferred=not args.hide_inferred,
            confirmed_only=args.confirmed_only,
            limit=args.limit,
        )
    )
    print(json.dumps(asdict(response), indent=2))
    return 0


def timeline_command(args: argparse.Namespace) -> int:
    paths = _paths(args.data_dir)
    database = BrainclutchDatabase(paths.database)
    database.migrate()
    response = GraphTimelineEngine(database).timeline(
        TimelineRequest(
            granularity=args.granularity,
            connector_id=args.connector,
            source_type=args.source_type,
            date_from=_date_boundary(args.date_from),
            date_to=_date_boundary(args.date_to, end=True),
            project=args.project,
            topic=args.topic,
            entity=args.entity,
            query=args.query,
            limit=args.limit,
            offset=args.offset,
        )
    )
    print(json.dumps(response, indent=2))
    return 0


def ai_configure_command(args: argparse.Namespace) -> int:
    paths = _paths(args.data_dir)
    database = BrainclutchDatabase(paths.database)
    database.migrate()
    database.set_local_ai_settings(
        provider=args.provider,
        endpoint=args.endpoint,
        generation_model=args.generation_model,
        embedding_model=args.embedding_model,
    )
    print(json.dumps(database.local_ai_snapshot(limit=0), indent=2))
    return 0


def ai_status_command(args: argparse.Namespace) -> int:
    paths = _paths(args.data_dir)
    database = BrainclutchDatabase(paths.database)
    database.migrate()
    snapshot = database.local_ai_snapshot()
    try:
        snapshot["health"] = asyncio.run(LocalAIService(database).health())
        snapshot["available"] = True
    except Exception as exc:
        snapshot["health"] = {"error": str(exc)}
        snapshot["available"] = False
    print(json.dumps(snapshot, indent=2))
    return 0


def ai_summarize_command(args: argparse.Namespace) -> int:
    paths = _paths(args.data_dir)
    database = BrainclutchDatabase(paths.database)
    database.migrate()
    result = asyncio.run(LocalAIService(database).summarize(args.observation, model=args.model))
    print(json.dumps(result, indent=2))
    return 0


def ai_extract_command(args: argparse.Namespace) -> int:
    paths = _paths(args.data_dir)
    database = BrainclutchDatabase(paths.database)
    database.migrate()
    result = asyncio.run(LocalAIService(database).extract(args.observation, model=args.model))
    print(json.dumps(result, indent=2))
    return 0


def ai_embed_command(args: argparse.Namespace) -> int:
    paths = _paths(args.data_dir)
    database = BrainclutchDatabase(paths.database)
    database.migrate()
    result = asyncio.run(LocalAIService(database).embed(args.memory_type, args.memory_id, model=args.model))
    print(json.dumps(result, indent=2))
    return 0


def index_refresh_command(args: argparse.Namespace) -> int:
    paths = _paths(args.data_dir)
    database = BrainclutchDatabase(paths.database)
    database.migrate()
    print(json.dumps(ClutchIndexService(database).refresh(), indent=2))
    return 0


def index_show_command(args: argparse.Namespace) -> int:
    paths = _paths(args.data_dir)
    database = BrainclutchDatabase(paths.database)
    database.migrate()
    result = ClutchIndexService(database).snapshot(
        category=args.category,
        owner_scope=args.scope,
        claim_status=args.status,
        limit=args.limit,
    )
    print(json.dumps(result, indent=2))
    return 0


def index_evidence_command(args: argparse.Namespace) -> int:
    paths = _paths(args.data_dir)
    database = BrainclutchDatabase(paths.database)
    database.migrate()
    result = ClutchIndexService(database).evidence(args.entry_id)
    if result is None:
        raise SystemExit("Clutch Index entry not found")
    print(json.dumps(result, indent=2))
    return 0


def agent_ask_command(args: argparse.Namespace) -> int:
    paths = _paths(args.data_dir)
    database = BrainclutchDatabase(paths.database)
    database.migrate()
    result = asyncio.run(ReadOnlyResearchAgent(
        database, policy=AgentPolicy(max_steps=args.max_steps)
    ).ask(args.question, model=args.model))
    print(json.dumps(result, indent=2))
    return 0


def agent_history_command(args: argparse.Namespace) -> int:
    paths = _paths(args.data_dir)
    database = BrainclutchDatabase(paths.database)
    database.migrate()
    print(json.dumps(database.agent_runs_snapshot(limit=args.limit), indent=2))
    return 0


def agent_show_command(args: argparse.Namespace) -> int:
    paths = _paths(args.data_dir)
    database = BrainclutchDatabase(paths.database)
    database.migrate()
    result = database.agent_run_detail(args.run_id)
    if result is None:
        raise SystemExit("Agent run not found")
    print(json.dumps(result, indent=2))
    return 0


def _mcp_database(args: argparse.Namespace) -> BrainclutchDatabase:
    paths = _paths(args.data_dir)
    database = BrainclutchDatabase(paths.database)
    database.migrate()
    return database


def mcp_token_create_command(args: argparse.Namespace) -> int:
    database = _mcp_database(args)
    if database.mcp_access_snapshot(limit=0)["authentication"] == "configured":
        raise SystemExit("MCP authentication is already configured; use 'mcp token rotate' instead")
    token, token_hash = generate_access_token()
    database.configure_mcp_access(token_hash=token_hash, domains=args.domain or ["private"])
    print(json.dumps({
        "status": "created", "token": token, "token_environment": MCP_TOKEN_ENV,
        "allowed_domains": args.domain or ["private"],
        "warning": "This token is shown once. Brainclutch stores only its SHA-256 hash.",
    }, indent=2))
    return 0


def mcp_token_rotate_command(args: argparse.Namespace) -> int:
    database = _mcp_database(args)
    current = database.mcp_access_snapshot(limit=0)
    domains = args.domain or current["allowed_domains"] or ["private"]
    token, token_hash = generate_access_token()
    database.configure_mcp_access(token_hash=token_hash, domains=domains)
    print(json.dumps({
        "status": "rotated", "token": token, "token_environment": MCP_TOKEN_ENV,
        "allowed_domains": domains,
        "warning": "The prior token is now invalid. This replacement is shown once.",
    }, indent=2))
    return 0


def mcp_token_revoke_command(args: argparse.Namespace) -> int:
    database = _mcp_database(args)
    database.disable_mcp_access()
    print(json.dumps({"status": "revoked", "enabled": False}, indent=2))
    return 0


def mcp_domains_command(args: argparse.Namespace) -> int:
    database = _mcp_database(args)
    database.set_mcp_domains(args.domain)
    print(json.dumps(database.mcp_access_snapshot(limit=0), indent=2))
    return 0


def mcp_status_command(args: argparse.Namespace) -> int:
    print(json.dumps(_mcp_database(args).mcp_access_snapshot(limit=args.limit), indent=2))
    return 0


def mcp_history_command(args: argparse.Namespace) -> int:
    print(json.dumps({"invocations": _mcp_database(args).mcp_invocations_snapshot(limit=args.limit)}, indent=2))
    return 0


def mcp_serve_command(args: argparse.Namespace) -> int:
    database = _mcp_database(args)
    if not database.mcp_access_snapshot(limit=0)["enabled"]:
        raise SystemExit("MCP is disabled; create a local access token first")
    if args.transport == "stdio":
        try:
            return run_stdio(database)
        except PermissionError as exc:
            raise SystemExit(str(exc)) from exc
    server = create_mcp_http_server(database, host=args.host, port=args.port)
    host, port = server.server_address[:2]
    print(f"Brainclutch MCP is running locally at http://{host}:{port}/mcp")
    print("Bearer authentication is required; no token is stored or printed by the server.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


def _plugin_service(args: argparse.Namespace) -> PluginService:
    paths = _paths(args.data_dir)
    database = BrainclutchDatabase(paths.database)
    database.migrate()
    return PluginService(database, paths)


def plugins_install_command(args: argparse.Namespace) -> int:
    print(json.dumps(_plugin_service(args).install(Path(args.manifest)), indent=2))
    return 0


def plugins_install_builtin_command(args: argparse.Namespace) -> int:
    print(json.dumps(_plugin_service(args).install_builtin(args.plugin_id), indent=2))
    return 0


def plugins_catalog_command(args: argparse.Namespace) -> int:
    print(json.dumps({"catalog": _plugin_service(args).catalog()}, indent=2))
    return 0


def plugins_status_command(args: argparse.Namespace) -> int:
    service = _plugin_service(args)
    print(json.dumps(service.snapshot(run_limit=args.run_limit, event_limit=args.event_limit), indent=2))
    return 0


def plugins_grant_command(args: argparse.Namespace) -> int:
    print(json.dumps(_plugin_service(args).grant(args.plugin_id, allow_network=args.allow_network), indent=2))
    return 0


def plugins_revoke_command(args: argparse.Namespace) -> int:
    print(json.dumps(_plugin_service(args).revoke(args.plugin_id), indent=2))
    return 0


def plugins_enable_command(args: argparse.Namespace) -> int:
    print(json.dumps(_plugin_service(args).enable(args.plugin_id, True), indent=2))
    return 0


def plugins_disable_command(args: argparse.Namespace) -> int:
    print(json.dumps(_plugin_service(args).enable(args.plugin_id, False), indent=2))
    return 0


def plugins_network_mode_command(args: argparse.Namespace) -> int:
    service = _plugin_service(args)
    service.database.set_network_mode(args.mode)
    print(json.dumps(service.database.plugins_snapshot(run_limit=0, event_limit=0), indent=2))
    return 0


def plugins_run_command(args: argparse.Namespace) -> int:
    inputs: dict[str, str] = {}
    for item in args.input:
        key, separator, value = item.partition("=")
        if not separator or not key or key in inputs:
            raise SystemExit("each --input must be a unique NAME=VALUE pair")
        inputs[key] = value
    print(json.dumps(_plugin_service(args).run(args.plugin_id, inputs), indent=2))
    return 0


def plugins_sandbox_probe_command(args: argparse.Namespace) -> int:
    service = _plugin_service(args)
    print(json.dumps(PluginSandbox(service.paths).probe(), indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="brainclutch", description="Brainclutch local memory core")
    parser.add_argument("--data-dir", help="Local Brainclutch data directory (default: ~/.brainclutch)")
    commands = parser.add_subparsers(dest="command", required=True)

    initialize = commands.add_parser("init", help="Create the local data directory and SQLite schema")
    initialize.set_defaults(func=init_command)

    status = commands.add_parser("status", help="Show local database and privacy status")
    status.set_defaults(func=status_command)

    importer = commands.add_parser("import", help="Import user-owned local data without modifying it")
    importer.add_argument("source", help="File, archive, copied browser history, export, or vault path")
    importer.add_argument(
        "--connector",
        choices=("auto", "files", "obsidian", "chatgpt", "transcript", "browser", "email", "social"),
        default="auto",
        help="Connector type (default: auto-detect)",
    )
    importer.set_defaults(func=import_command)

    search = commands.add_parser("search", help="Search local memory with BM25 and metadata filters")
    search.add_argument("query", nargs="?", default="", help="Search text; omit to browse filtered memory")
    search.add_argument("--mode", choices=("full_text", "exact"), default="full_text")
    search.add_argument("--type", dest="memory_type", action="append", choices=("observation", "episode", "entity", "signal", "note"))
    search.add_argument("--connector")
    search.add_argument("--source-type")
    search.add_argument("--source", help="Part of the source URI or filename")
    search.add_argument("--from", dest="date_from")
    search.add_argument("--to", dest="date_to")
    search.add_argument("--scope", choices=("private", "public", "algorithmic"))
    search.add_argument("--status", choices=("observed", "inferred", "user_confirmed", "contradicted", "unknown"))
    search.add_argument("--entity")
    search.add_argument("--project")
    search.add_argument("--confidence", type=float)
    search.add_argument("--limit", type=int, default=25)
    search.add_argument("--offset", type=int, default=0)
    search.set_defaults(func=search_command)

    graph = commands.add_parser("graph", help="Inspect the local evidence-backed entity graph")
    graph.add_argument("--center")
    graph.add_argument("--depth", type=int, default=1)
    graph.add_argument("--query")
    graph.add_argument("--entity-type")
    graph.add_argument("--connector")
    graph.add_argument("--from", dest="date_from")
    graph.add_argument("--to", dest="date_to")
    graph.add_argument("--confidence", type=float, default=0.0)
    graph.add_argument("--hide-inferred", action="store_true")
    graph.add_argument("--confirmed-only", action="store_true")
    graph.add_argument("--limit", type=int, default=60)
    graph.set_defaults(func=graph_command)

    timeline = commands.add_parser("timeline", help="Browse immutable Episodes chronologically")
    timeline.add_argument("--granularity", choices=("day", "week", "month", "year"), default="month")
    timeline.add_argument("--connector")
    timeline.add_argument("--source-type")
    timeline.add_argument("--from", dest="date_from")
    timeline.add_argument("--to", dest="date_to")
    timeline.add_argument("--project")
    timeline.add_argument("--topic")
    timeline.add_argument("--entity")
    timeline.add_argument("--query")
    timeline.add_argument("--limit", type=int, default=200)
    timeline.add_argument("--offset", type=int, default=0)
    timeline.set_defaults(func=timeline_command)

    ai = commands.add_parser("ai", help="Use a loopback-only Ollama or LM Studio model")
    ai_commands = ai.add_subparsers(dest="ai_command", required=True)

    ai_status = ai_commands.add_parser("status", help="Check the configured local model server")
    ai_status.set_defaults(func=ai_status_command)

    ai_configure = ai_commands.add_parser("configure", help="Configure a loopback-only local model provider")
    ai_configure.add_argument("--provider", choices=("ollama", "openai-compatible"), required=True)
    ai_configure.add_argument("--endpoint", required=True, help="HTTP loopback URL, such as http://127.0.0.1:11434")
    ai_configure.add_argument("--generation-model", default="")
    ai_configure.add_argument("--embedding-model", default="")
    ai_configure.set_defaults(func=ai_configure_command)

    ai_summarize = ai_commands.add_parser("summarize", help="Create an inferred, evidence-backed local summary")
    ai_summarize.add_argument("--observation", action="append", required=True)
    ai_summarize.add_argument("--model")
    ai_summarize.set_defaults(func=ai_summarize_command)

    ai_extract = ai_commands.add_parser("extract", help="Extract inferred entities and sufficiently supported signals")
    ai_extract.add_argument("--observation", action="append", required=True)
    ai_extract.add_argument("--model")
    ai_extract.set_defaults(func=ai_extract_command)

    ai_embed = ai_commands.add_parser("embed", help="Generate a local embedding for one memory record")
    ai_embed.add_argument("memory_type", choices=("observation", "episode", "entity", "signal", "note"))
    ai_embed.add_argument("memory_id")
    ai_embed.add_argument("--model")
    ai_embed.set_defaults(func=ai_embed_command)

    index = commands.add_parser("index", help="Build or inspect the evidence-linked Clutch Index")
    index_commands = index.add_subparsers(dest="index_command", required=True)
    index_refresh = index_commands.add_parser("refresh", help="Create a new immutable derived index generation")
    index_refresh.set_defaults(func=index_refresh_command)
    index_show = index_commands.add_parser("show", help="Show the current Clutch Index generation")
    index_show.add_argument("--category", choices=(
        "current_projects", "important_people", "organizations", "topics", "recurring_interests",
        "accounts", "domains", "recent_focus", "active_notes", "recent_changes", "unresolved_questions",
    ))
    index_show.add_argument("--scope", choices=("private", "public", "algorithmic"))
    index_show.add_argument("--status", choices=("observed", "inferred", "user_confirmed", "contradicted", "unknown"))
    index_show.add_argument("--limit", type=int, default=200)
    index_show.set_defaults(func=index_show_command)
    index_evidence = index_commands.add_parser("evidence", help="Show evidence for one derived index entry")
    index_evidence.add_argument("entry_id")
    index_evidence.set_defaults(func=index_evidence_command)

    agent = commands.add_parser("agent", help="Run the bounded local read-only research agent")
    agent_commands = agent.add_subparsers(dest="agent_command", required=True)
    agent_ask = agent_commands.add_parser("ask", help="Research a question with cited local evidence")
    agent_ask.add_argument("question")
    agent_ask.add_argument("--model")
    agent_ask.add_argument("--max-steps", type=int, choices=range(1, 9), default=8)
    agent_ask.set_defaults(func=agent_ask_command)
    agent_history = agent_commands.add_parser("history", help="List recent immutable agent runs")
    agent_history.add_argument("--limit", type=int, default=25)
    agent_history.set_defaults(func=agent_history_command)
    agent_show = agent_commands.add_parser("show", help="Inspect one agent answer, steps, and citations")
    agent_show.add_argument("run_id")
    agent_show.set_defaults(func=agent_show_command)

    mcp = commands.add_parser("mcp", help="Expose authenticated local memory through read-only MCP")
    mcp_commands = mcp.add_subparsers(dest="mcp_command", required=True)
    mcp_token = mcp_commands.add_parser("token", help="Create, rotate, or revoke the local MCP token")
    mcp_token_commands = mcp_token.add_subparsers(dest="mcp_token_command", required=True)
    mcp_token_create = mcp_token_commands.add_parser("create", help="Create the first MCP access token")
    mcp_token_create.add_argument("--domain", action="append", choices=("private", "public", "algorithmic"))
    mcp_token_create.set_defaults(func=mcp_token_create_command)
    mcp_token_rotate = mcp_token_commands.add_parser("rotate", help="Invalidate the prior token and create a replacement")
    mcp_token_rotate.add_argument("--domain", action="append", choices=("private", "public", "algorithmic"))
    mcp_token_rotate.set_defaults(func=mcp_token_rotate_command)
    mcp_token_revoke = mcp_token_commands.add_parser("revoke", help="Disable MCP and invalidate its token")
    mcp_token_revoke.set_defaults(func=mcp_token_revoke_command)
    mcp_domains = mcp_commands.add_parser("domains", help="Set domains accessible to the current MCP token")
    mcp_domains.add_argument("--domain", action="append", required=True, choices=("private", "public", "algorithmic"))
    mcp_domains.set_defaults(func=mcp_domains_command)
    mcp_status = mcp_commands.add_parser("status", help="Show MCP policy without revealing the token hash")
    mcp_status.add_argument("--limit", type=int, default=12)
    mcp_status.set_defaults(func=mcp_status_command)
    mcp_history = mcp_commands.add_parser("history", help="Show append-only MCP invocation history")
    mcp_history.add_argument("--limit", type=int, default=25)
    mcp_history.set_defaults(func=mcp_history_command)
    mcp_serve = mcp_commands.add_parser("serve", help="Run the authenticated read-only MCP server")
    mcp_serve.add_argument("--transport", choices=("stdio", "http"), default="stdio")
    mcp_serve.add_argument("--host", default="127.0.0.1", help="Loopback host only for HTTP transport")
    mcp_serve.add_argument("--port", type=int, default=7420, help="HTTP transport port")
    mcp_serve.set_defaults(func=mcp_serve_command)

    plugins = commands.add_parser("plugins", help="Manage isolated, permissioned research plugins")
    plugin_commands = plugins.add_subparsers(dest="plugin_command", required=True)
    plugin_install = plugin_commands.add_parser("install", help="Validate and install an immutable local JSON manifest")
    plugin_install.add_argument("manifest")
    plugin_install.set_defaults(func=plugins_install_command)
    plugin_install_builtin = plugin_commands.add_parser("install-builtin", help="Install one source-reviewed built-in adapter disabled")
    plugin_install_builtin.add_argument("plugin_id", choices=("github-public-profile", "github-public-repository"))
    plugin_install_builtin.set_defaults(func=plugins_install_builtin_command)
    plugin_catalog = plugin_commands.add_parser("catalog", help="List source-reviewed built-in adapters without installing them")
    plugin_catalog.set_defaults(func=plugins_catalog_command)
    plugin_status = plugin_commands.add_parser("status", help="Show plugins, permission state, runs, and network events")
    plugin_status.add_argument("--run-limit", type=int, default=25)
    plugin_status.add_argument("--event-limit", type=int, default=50)
    plugin_status.set_defaults(func=plugins_status_command)
    plugin_grant = plugin_commands.add_parser("grant", help="Explicitly grant exactly the manifest permissions")
    plugin_grant.add_argument("plugin_id")
    plugin_grant.add_argument("--allow-network", action="store_true", help="Required confirmation for a network plugin")
    plugin_grant.set_defaults(func=plugins_grant_command)
    plugin_revoke = plugin_commands.add_parser("revoke", help="Revoke permissions and disable a plugin")
    plugin_revoke.add_argument("plugin_id")
    plugin_revoke.set_defaults(func=plugins_revoke_command)
    plugin_enable = plugin_commands.add_parser("enable", help="Enable a plugin after permission grant")
    plugin_enable.add_argument("plugin_id")
    plugin_enable.set_defaults(func=plugins_enable_command)
    plugin_disable = plugin_commands.add_parser("disable", help="Disable a plugin without deleting its history")
    plugin_disable.add_argument("plugin_id")
    plugin_disable.set_defaults(func=plugins_disable_command)
    plugin_mode = plugin_commands.add_parser("network-mode", help="Switch explicitly between Offline and Research Mode")
    plugin_mode.add_argument("mode", choices=("offline", "research"))
    plugin_mode.set_defaults(func=plugins_network_mode_command)
    plugin_run = plugin_commands.add_parser("run", help="Run one enabled allow-listed adapter with explicit inputs")
    plugin_run.add_argument("plugin_id")
    plugin_run.add_argument("--input", action="append", default=[], metavar="NAME=VALUE")
    plugin_run.set_defaults(func=plugins_run_command)
    plugin_probe = plugin_commands.add_parser("sandbox-probe", help="Verify the constrained worker environment")
    plugin_probe.set_defaults(func=plugins_sandbox_probe_command)

    serve = commands.add_parser("serve", help="Run the localhost-only dashboard")
    serve.add_argument("--host", default="127.0.0.1", help="Loopback host only")
    serve.add_argument("--port", default=7419, type=int)
    serve.add_argument("--open", action="store_true", help="Open the dashboard in the default browser")
    serve.set_defaults(func=serve_command)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
