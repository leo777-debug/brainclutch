from __future__ import annotations

import json
import hashlib
import hmac
import sqlite3
import struct
import uuid
from contextlib import contextmanager
from importlib.resources import files
from pathlib import Path
from typing import Any, Iterable, Iterator

from .models import (
    EdgeInput,
    EntityInput,
    EpisodeInput,
    ImportedRecord,
    NoteInput,
    ObservationInput,
    SignalInput,
    SourceRecordInput,
    utc_now,
)


def _id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}"


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


class BrainclutchDatabase:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def connect(self, *, readonly: bool = False) -> Iterator[sqlite3.Connection]:
        if readonly:
            uri = f"file:{self.path.as_posix()}?mode=ro"
            connection = sqlite3.connect(uri, uri=True)
        else:
            connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 5000")
        if not readonly:
            connection.execute("PRAGMA journal_mode = WAL")
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def migrate(self) -> None:
        migration_root = files("brainclutch.migrations")
        with self.connect() as connection:
            connection.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations "
                "(version TEXT PRIMARY KEY, applied_at TEXT NOT NULL)"
            )
            applied = {
                row[0]
                for row in connection.execute("SELECT version FROM schema_migrations")
            }
            for migration in sorted(migration_root.iterdir(), key=lambda item: item.name):
                if migration.suffix != ".sql" or migration.name in applied:
                    continue
                connection.executescript(migration.read_text(encoding="utf-8"))
                connection.execute(
                    "INSERT INTO schema_migrations(version, applied_at) VALUES (?, ?)",
                    (migration.name, utc_now()),
                )
            self._seed_defaults(connection)
            connection.execute("PRAGMA optimize")

    @staticmethod
    def _seed_defaults(connection: sqlite3.Connection) -> None:
        now = utc_now()
        connection.execute(
            "INSERT OR IGNORE INTO connectors "
            "(id, name, version, network_required, filesystem_read, filesystem_write, network, external_modify, enabled, created_at) "
            "VALUES ('brainclutch-core', 'Brainclutch Core', '1.0.0', 0, 1, 0, 0, 0, 1, ?)",
            (now,),
        )
        defaults = {
            "network_mode": "offline",
            "telemetry": False,
            "analytics": False,
            "crash_upload": False,
            "ai_inference": "local",
            "embedding_generation": "local",
            "brainclutch_cloud": "none",
            "source_write_capability": "disabled",
            "local_ai_provider": "ollama",
            "local_ai_endpoint": "http://127.0.0.1:11434",
            "local_ai_generation_model": "",
            "local_ai_embedding_model": "",
            "mcp_enabled": False,
            "mcp_auth_token_hash": "",
            "mcp_allowed_domains": ["private"],
            "mcp_protocol_version": "2025-11-25",
        }
        connection.executemany(
            "INSERT OR IGNORE INTO settings(key, value, updated_at) VALUES (?, ?, ?)",
            [(key, _json(value), now) for key, value in defaults.items()],
        )

    def add_source_record(self, record: SourceRecordInput) -> str:
        record_id = _id("src")
        with self.connect() as connection:
            connection.execute(
                "INSERT INTO source_records "
                "(id, connector_id, source_type, source_uri, external_id, original_timestamp, collected_at, content_hash, raw_metadata, local_evidence_path, owner_scope, permission_scope, network_origin) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    record_id,
                    record.connector_id,
                    record.source_type,
                    record.source_uri,
                    record.external_id,
                    record.original_timestamp,
                    record.collected_at,
                    record.content_hash,
                    _json(record.raw_metadata),
                    record.local_evidence_path,
                    record.owner_scope.value,
                    record.permission_scope,
                    int(record.network_origin),
                ),
            )
        return record_id

    def add_observation(self, observation: ObservationInput) -> str:
        observation_id = _id("obs")
        with self.connect() as connection:
            connection.execute(
                "INSERT INTO observations "
                "(id, source_record_id, timestamp, text, structured_metadata, entity_mentions, importance, session_id, claim_status, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    observation_id,
                    observation.source_record_id,
                    observation.timestamp,
                    observation.text,
                    _json(observation.structured_metadata),
                    _json(observation.entity_mentions),
                    observation.importance,
                    observation.session_id,
                    observation.claim_status.value,
                    observation.created_at,
                ),
            )
        return observation_id

    def add_entity(self, entity: EntityInput, evidence_ids: Iterable[str]) -> str:
        evidence_ids = list(dict.fromkeys(evidence_ids))
        if not evidence_ids:
            raise ValueError("entities require at least one supporting observation")
        entity_id = _id("ent")
        with self.connect() as connection:
            connection.execute(
                "INSERT INTO entities "
                "(id, type, canonical_name, aliases, properties, confidence, claim_status, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    entity_id,
                    entity.type,
                    entity.canonical_name,
                    _json(entity.aliases),
                    _json(entity.properties),
                    entity.confidence,
                    entity.claim_status.value,
                    entity.created_at,
                    entity.created_at,
                ),
            )
            connection.executemany(
                "INSERT INTO entity_evidence(entity_id, observation_id, created_at) VALUES (?, ?, ?)",
                [(entity_id, evidence_id, utc_now()) for evidence_id in evidence_ids],
            )
        return entity_id

    def add_episode(self, episode: EpisodeInput) -> str:
        episode_id = _id("ep")
        with self.connect() as connection:
            connection.execute(
                "INSERT INTO episodes "
                "(id, title, summary, timestamp, source_record_id, session_id, created_at, confidence, metadata, claim_status) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    episode_id,
                    episode.title,
                    episode.summary,
                    episode.timestamp,
                    episode.source_record_id,
                    episode.session_id,
                    episode.created_at,
                    episode.confidence,
                    _json(episode.metadata),
                    episode.claim_status.value,
                ),
            )
        return episode_id

    def add_signal(self, signal: SignalInput) -> str:
        evidence_ids = list(dict.fromkeys(signal.supporting_observation_ids))
        if not evidence_ids:
            raise ValueError("signals require supporting observations")
        signal_id = _id("sig")
        with self.connect() as connection:
            placeholders = ",".join("?" for _ in evidence_ids)
            found = connection.execute(
                f"SELECT COUNT(*) FROM observations WHERE id IN ({placeholders})",
                evidence_ids,
            ).fetchone()[0]
            if found != len(evidence_ids):
                raise ValueError("every signal evidence id must reference an observation")
            connection.execute(
                "INSERT INTO signals "
                "(id, type, statement, confidence, first_observed, last_observed, evidence_count, status, supporting_observation_ids, inference_method, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    signal_id,
                    signal.type,
                    signal.statement,
                    signal.confidence,
                    signal.first_observed,
                    signal.last_observed,
                    len(evidence_ids),
                    signal.status.value,
                    _json(evidence_ids),
                    signal.inference_method,
                    signal.created_at,
                ),
            )
        return signal_id

    def add_signal_evolution(self, from_signal_id: str, to_signal_id: str) -> str:
        if not from_signal_id or not to_signal_id or from_signal_id == to_signal_id:
            raise ValueError("signal evolution requires two different Signals")
        evolution_id = _id("sigevo")
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT id, created_at FROM signals WHERE id IN (?, ?)",
                (from_signal_id, to_signal_id),
            ).fetchall()
            signals = {row["id"]: row for row in rows}
            if set(signals) != {from_signal_id, to_signal_id}:
                raise ValueError("signal evolution endpoints must reference existing Signals")
            if signals[to_signal_id]["created_at"] < signals[from_signal_id]["created_at"]:
                raise ValueError("an evolved Signal cannot predate its predecessor")
            if connection.execute(
                "SELECT 1 FROM signal_evolution WHERE from_signal_id=? OR to_signal_id=?",
                (from_signal_id, to_signal_id),
            ).fetchone():
                raise ValueError("a Signal can have only one predecessor and one successor")
            cycle = connection.execute(
                "WITH RECURSIVE descendants(id) AS ("
                "SELECT to_signal_id FROM signal_evolution WHERE from_signal_id=? "
                "UNION SELECT evolution.to_signal_id FROM signal_evolution evolution "
                "JOIN descendants ON evolution.from_signal_id=descendants.id"
                ") SELECT 1 FROM descendants WHERE id=? LIMIT 1",
                (to_signal_id, from_signal_id),
            ).fetchone()
            if cycle:
                raise ValueError("signal evolution cannot create a cycle")
            connection.execute(
                "INSERT INTO signal_evolution(id, from_signal_id, relationship, to_signal_id, created_at) "
                "VALUES (?, ?, 'EVOLVED_TO', ?, ?)",
                (evolution_id, from_signal_id, to_signal_id, utc_now()),
            )
        return evolution_id

    def signal_evolution(self, signal_id: str) -> list[dict[str, Any]]:
        with self.connect(readonly=True) as connection:
            exists = connection.execute("SELECT 1 FROM signals WHERE id=?", (signal_id,)).fetchone()
            if not exists:
                raise ValueError("Signal does not exist")
            rows = connection.execute(
                "SELECT evolution.id, evolution.from_signal_id, evolution.relationship, evolution.to_signal_id, "
                "evolution.created_at, previous.statement AS from_statement, successor.statement AS to_statement "
                "FROM signal_evolution evolution "
                "JOIN signals previous ON previous.id=evolution.from_signal_id "
                "JOIN signals successor ON successor.id=evolution.to_signal_id "
                "WHERE evolution.from_signal_id=? OR evolution.to_signal_id=? "
                "ORDER BY evolution.created_at, evolution.id",
                (signal_id, signal_id),
            ).fetchall()
        return [dict(row) for row in rows]

    def add_note(self, note: NoteInput) -> str:
        note_id = _id("note")
        with self.connect() as connection:
            connection.execute(
                "INSERT INTO notes "
                "(id, type, title, content, state, source_record_id, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    note_id,
                    note.type,
                    note.title,
                    note.content,
                    note.state.value,
                    note.source_record_id,
                    note.created_at,
                    note.created_at,
                ),
            )
        return note_id

    def add_edge(self, edge: EdgeInput, evidence_ids: Iterable[str]) -> str:
        evidence_ids = list(dict.fromkeys(evidence_ids))
        if not evidence_ids:
            raise ValueError("edges require at least one supporting observation")
        edge_id = _id("edge")
        with self.connect() as connection:
            connection.execute(
                "INSERT INTO edges "
                "(id, from_entity_id, relationship, to_entity_id, confidence, claim_status, properties, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    edge_id,
                    edge.from_entity_id,
                    edge.relationship,
                    edge.to_entity_id,
                    edge.confidence,
                    edge.claim_status.value,
                    _json(edge.properties),
                    edge.created_at,
                ),
            )
            connection.executemany(
                "INSERT INTO edge_evidence(edge_id, observation_id, created_at) VALUES (?, ?, ?)",
                [(edge_id, evidence_id, utc_now()) for evidence_id in evidence_ids],
            )
        return edge_id

    def register_connector(self, manifest: Any) -> None:
        with self.connect() as connection:
            connection.execute(
                "INSERT INTO connectors "
                "(id, name, version, network_required, filesystem_read, filesystem_write, network, external_modify, enabled, created_at) "
                "VALUES (?, ?, ?, ?, ?, 0, ?, 0, 1, ?) "
                "ON CONFLICT(id) DO UPDATE SET name=excluded.name, version=excluded.version, "
                "network_required=excluded.network_required, filesystem_read=excluded.filesystem_read, "
                "network=excluded.network, enabled=1",
                (
                    manifest.id,
                    manifest.name,
                    manifest.version,
                    int(manifest.network_required),
                    int(manifest.filesystem_read),
                    int(manifest.network),
                    utc_now(),
                ),
            )

    def start_connector_run(self, connector_id: str) -> str:
        run_id = _id("run")
        with self.connect() as connection:
            connection.execute(
                "INSERT INTO connector_runs(id, connector_id, started_at, status) VALUES (?, ?, ?, 'running')",
                (run_id, connector_id, utc_now()),
            )
        return run_id

    def finish_connector_run(self, run_id: str, *, status: str, records_created: int, error: str | None = None) -> None:
        if status not in {"succeeded", "failed"}:
            raise ValueError("connector run status must be succeeded or failed")
        with self.connect() as connection:
            connection.execute(
                "UPDATE connector_runs SET finished_at = ?, status = ?, records_created = ?, error = ? WHERE id = ?",
                (utc_now(), status, records_created, error, run_id),
            )

    def store_imported_record(self, record: ImportedRecord, evidence_path: Path) -> tuple[str, bool, int]:
        if not record.observations:
            raise ValueError("an imported record requires at least one observation")
        with self.connect() as connection:
            existing = connection.execute(
                "SELECT id FROM source_records WHERE connector_id = ? AND source_uri = ? AND content_hash = ?",
                (record.connector_id, record.source_uri, record.content_hash),
            ).fetchone()
            if existing:
                return existing["id"], False, 0

            source_id = _id("src")
            now = utc_now()
            inserted = connection.execute(
                "INSERT OR IGNORE INTO source_records "
                "(id, connector_id, source_type, source_uri, external_id, original_timestamp, collected_at, content_hash, raw_metadata, local_evidence_path, owner_scope, permission_scope, network_origin) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'read_only', ?)",
                (
                    source_id,
                    record.connector_id,
                    record.source_type,
                    record.source_uri,
                    record.external_id,
                    record.original_timestamp,
                    now,
                    record.content_hash,
                    _json(record.raw_metadata),
                    str(evidence_path),
                    record.owner_scope.value,
                    int(record.network_origin),
                ),
            )
            if inserted.rowcount == 0:
                existing = connection.execute(
                    "SELECT id FROM source_records WHERE connector_id = ? AND source_uri = ? AND content_hash = ?",
                    (record.connector_id, record.source_uri, record.content_hash),
                ).fetchone()
                if existing:
                    return existing["id"], False, 0
                raise RuntimeError("source record insert was ignored without an existing identity")
            observation_ids: list[str] = []
            for imported in record.observations:
                observation_id = _id("obs")
                observation_ids.append(observation_id)
                connection.execute(
                    "INSERT INTO observations "
                    "(id, source_record_id, timestamp, text, structured_metadata, entity_mentions, importance, session_id, claim_status, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'observed', ?)",
                    (
                        observation_id,
                        source_id,
                        imported.timestamp,
                        imported.text,
                        _json(imported.structured_metadata),
                        _json(imported.entity_mentions),
                        imported.importance,
                        record.session_id,
                        now,
                    ),
                )
            connection.execute(
                "INSERT INTO episodes "
                "(id, title, summary, timestamp, source_record_id, session_id, created_at, confidence, metadata, claim_status) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, 1.0, ?, 'observed')",
                (
                    _id("ep"),
                    record.title,
                    record.summary,
                    record.original_timestamp,
                    source_id,
                    record.session_id,
                    now,
                    _json({"observation_ids": observation_ids}),
                ),
            )
            return source_id, True, len(observation_ids)

    def connectors_snapshot(self) -> list[dict[str, Any]]:
        with self.connect(readonly=True) as connection:
            rows = connection.execute(
                "SELECT c.id, c.name, c.version, c.network_required, c.enabled, "
                "COUNT(DISTINCT sr.id) AS source_records, MAX(cr.finished_at) AS last_run, "
                "COALESCE((SELECT status FROM connector_runs latest WHERE latest.connector_id = c.id ORDER BY started_at DESC LIMIT 1), 'never_run') AS last_status "
                "FROM connectors c LEFT JOIN source_records sr ON sr.connector_id = c.id "
                "LEFT JOIN connector_runs cr ON cr.connector_id = c.id "
                "GROUP BY c.id ORDER BY c.name"
            ).fetchall()
            return [dict(row) for row in rows]

    def install_plugin(self, manifest: Any) -> bool:
        payload = manifest.to_dict()
        manifest_json = _json(payload)
        digest = hashlib.sha256(manifest_json.encode("utf-8")).hexdigest()
        now = utc_now()
        with self.connect() as connection:
            existing = connection.execute(
                "SELECT manifest_hash FROM plugins WHERE id=?", (manifest.id,)
            ).fetchone()
            if existing:
                if existing["manifest_hash"] != digest:
                    raise ValueError("a different immutable manifest is already installed for this plugin id")
                return False
            connection.execute(
                "INSERT INTO plugins(id, name, version, network_required, enabled, manifest, created_at, plugin_type, "
                "adapter_id, manifest_version, permissions, inputs, output_schema, license_spdx, manifest_hash, updated_at) "
                "VALUES (?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    manifest.id, manifest.name, manifest.version, int(manifest.network_required), manifest_json,
                    now, manifest.plugin_type, manifest.adapter_id, manifest.manifest_version,
                    _json(manifest.permissions), _json(list(manifest.inputs)), manifest.output_schema,
                    manifest.license_spdx, digest, now,
                ),
            )
            connection.execute(
                "INSERT INTO connectors(id, name, version, network_required, filesystem_read, filesystem_write, "
                "network, external_modify, enabled, created_at) VALUES (?, ?, ?, ?, 0, 0, ?, 0, 0, ?)",
                (manifest.connector_id, manifest.name, manifest.version, int(manifest.network_required), int(manifest.network_required), now),
            )
        return True

    def plugin_record(self, plugin_id: str) -> dict[str, Any] | None:
        with self.connect(readonly=True) as connection:
            row = connection.execute(
                "SELECT id, name, version, network_required, enabled, manifest, created_at, plugin_type, adapter_id, "
                "manifest_version, permissions, inputs, output_schema, license_spdx, manifest_hash, updated_at "
                "FROM plugins WHERE id=?", (plugin_id,),
            ).fetchone()
            if row is None:
                return None
            permission = connection.execute(
                "SELECT action, permissions, created_at FROM plugin_permission_events "
                "WHERE plugin_id=? ORDER BY created_at DESC, rowid DESC LIMIT 1", (plugin_id,),
            ).fetchone()
        item = dict(row)
        for key in ("manifest", "permissions", "inputs"):
            item[key] = json.loads(item[key])
        item["permission_event"] = dict(permission) if permission else None
        if item["permission_event"]:
            item["permission_event"]["permissions"] = json.loads(item["permission_event"]["permissions"])
        return item

    def plugins_snapshot(self, *, run_limit: int = 25, event_limit: int = 50) -> dict[str, Any]:
        if not 0 <= run_limit <= 100 or not 0 <= event_limit <= 200:
            raise ValueError("plugin snapshot limits are out of range")
        with self.connect(readonly=True) as connection:
            ids = [row["id"] for row in connection.execute("SELECT id FROM plugins ORDER BY name, id")]
            runs = [dict(row) for row in connection.execute(
                "SELECT id, plugin_id, started_at, finished_at, status, error, input_summary, permission_snapshot, "
                "network_access, result_count, output_summary, external_transmission "
                "FROM plugin_runs ORDER BY started_at DESC LIMIT ?", (run_limit,),
            )] if run_limit else []
            events = [dict(row) for row in connection.execute(
                "SELECT id, plugin_id, destination, purpose, input_category, occurred_at, plugin_run_id, status, "
                "data_sent, results_stored FROM network_events ORDER BY occurred_at DESC LIMIT ?", (event_limit,),
            )] if event_limit else []
        plugins = [self.plugin_record(plugin_id) for plugin_id in ids]
        for item in runs:
            for key in ("input_summary", "permission_snapshot", "output_summary"):
                item[key] = json.loads(item[key])
        for item in events:
            item["data_sent"] = json.loads(item["data_sent"])
        settings = self.get_settings()
        return {
            "network_mode": settings.get("network_mode", "offline"),
            "plugins": plugins,
            "runs": runs,
            "network_events": events,
            "arbitrary_code_execution": False,
            "source_filesystem_access": False,
            "brainclutch_database_access": False,
        }

    def set_network_mode(self, mode: str) -> None:
        if mode not in {"offline", "research"}:
            raise ValueError("network mode must be offline or research")
        with self.connect() as connection:
            connection.execute(
                "INSERT INTO settings(key, value, updated_at) VALUES ('network_mode', ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                (_json(mode), utc_now()),
            )

    def record_plugin_permission(self, plugin_id: str, *, action: str, permissions: dict[str, Any]) -> str:
        if action not in {"granted", "revoked"}:
            raise ValueError("plugin permission action must be granted or revoked")
        event_id = _id("grant")
        with self.connect() as connection:
            if connection.execute("SELECT 1 FROM plugins WHERE id=?", (plugin_id,)).fetchone() is None:
                raise ValueError("plugin is not installed")
            connection.execute(
                "INSERT INTO plugin_permission_events(id, plugin_id, action, permissions, created_at) VALUES (?, ?, ?, ?, ?)",
                (event_id, plugin_id, action, _json(permissions), utc_now()),
            )
            if action == "revoked":
                connection.execute("UPDATE plugins SET enabled=0, updated_at=? WHERE id=?", (utc_now(), plugin_id))
                connection.execute("UPDATE connectors SET enabled=0 WHERE id=?", (f"plugin-{plugin_id}",))
        return event_id

    def set_plugin_enabled(self, plugin_id: str, enabled: bool) -> None:
        with self.connect() as connection:
            plugin = connection.execute("SELECT id FROM plugins WHERE id=?", (plugin_id,)).fetchone()
            if plugin is None:
                raise ValueError("plugin is not installed")
            if enabled:
                permission = connection.execute(
                    "SELECT action FROM plugin_permission_events WHERE plugin_id=? ORDER BY created_at DESC, rowid DESC LIMIT 1",
                    (plugin_id,),
                ).fetchone()
                if permission is None or permission["action"] != "granted":
                    raise PermissionError("plugin permissions must be explicitly granted before enabling")
            connection.execute("UPDATE plugins SET enabled=?, updated_at=? WHERE id=?", (int(enabled), utc_now(), plugin_id))
            connection.execute("UPDATE connectors SET enabled=? WHERE id=?", (int(enabled), f"plugin-{plugin_id}"))

    def start_plugin_run(self, plugin_id: str, *, input_summary: dict[str, Any],
                         permission_snapshot: dict[str, Any], network_access: bool) -> str:
        run_id = _id("pluginrun")
        with self.connect() as connection:
            connection.execute(
                "INSERT INTO plugin_runs(id, plugin_id, started_at, status, input_summary, permission_snapshot, "
                "network_access, result_count, output_summary, external_transmission) "
                "VALUES (?, ?, ?, 'running', ?, ?, ?, 0, '{}', ?)",
                (
                    run_id, plugin_id, utc_now(), _json(input_summary), _json(permission_snapshot),
                    int(network_access), 0,
                ),
            )
        return run_id

    def finish_plugin_run(self, run_id: str, *, status: str, result_count: int = 0,
                          output_summary: dict[str, Any] | None = None, error: str | None = None,
                          external_transmission: bool = False) -> None:
        if status not in {"succeeded", "failed", "denied"}:
            raise ValueError("plugin run status is invalid")
        with self.connect() as connection:
            connection.execute(
                "UPDATE plugin_runs SET finished_at=?, status=?, result_count=?, output_summary=?, error=?, external_transmission=? "
                "WHERE id=? AND status='running'",
                (
                    utc_now(), status, max(0, result_count), _json(output_summary or {}),
                    error[:2_000] if error else None, int(external_transmission), run_id,
                ),
            )

    def record_network_event(self, *, plugin_id: str, destination: str, purpose: str,
                             input_category: str, plugin_run_id: str, status: str,
                             data_sent: dict[str, Any], results_stored: int) -> str:
        if status not in {"attempted", "succeeded", "failed", "denied"}:
            raise ValueError("network event status is invalid")
        event_id = _id("net")
        with self.connect() as connection:
            connection.execute(
                "INSERT INTO network_events(id, plugin_id, destination, purpose, input_category, occurred_at, "
                "plugin_run_id, status, data_sent, results_stored) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    event_id, plugin_id, destination[:253], purpose[:500], input_category[:500], utc_now(),
                    plugin_run_id, status, _json(data_sent), max(0, results_stored),
                ),
            )
        return event_id

    def get_settings(self) -> dict[str, Any]:
        with self.connect(readonly=True) as connection:
            return {
                row["key"]: json.loads(row["value"])
                for row in connection.execute("SELECT key, value FROM settings ORDER BY key")
            }

    def set_local_ai_settings(self, *, provider: str, endpoint: str, generation_model: str, embedding_model: str) -> None:
        if provider not in {"ollama", "openai-compatible"}:
            raise ValueError("unsupported local AI provider")
        from .local_models import validate_loopback_url

        endpoint = validate_loopback_url(endpoint)
        values = {
            "local_ai_provider": provider,
            "local_ai_endpoint": endpoint,
            "local_ai_generation_model": generation_model.strip(),
            "local_ai_embedding_model": embedding_model.strip(),
        }
        now = utc_now()
        with self.connect() as connection:
            connection.executemany(
                "INSERT INTO settings(key, value, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                [(key, _json(value), now) for key, value in values.items()],
            )

    @staticmethod
    def _validated_mcp_domains(domains: Iterable[str]) -> list[str]:
        allowed = {"private", "public", "algorithmic"}
        result = sorted(set(domains))
        if not result or any(item not in allowed for item in result):
            raise ValueError("MCP domains must contain private, public, or algorithmic")
        return result

    def configure_mcp_access(self, *, token_hash: str, domains: Iterable[str]) -> None:
        token_hash = token_hash.strip().lower()
        if len(token_hash) != 64 or any(character not in "0123456789abcdef" for character in token_hash):
            raise ValueError("MCP token hash must be a SHA-256 digest")
        values = {
            "mcp_enabled": True,
            "mcp_auth_token_hash": token_hash,
            "mcp_allowed_domains": self._validated_mcp_domains(domains),
            "mcp_protocol_version": "2025-11-25",
        }
        now = utc_now()
        with self.connect() as connection:
            connection.executemany(
                "INSERT INTO settings(key, value, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                [(key, _json(value), now) for key, value in values.items()],
            )

    def set_mcp_domains(self, domains: Iterable[str]) -> None:
        settings = self.get_settings()
        if not settings.get("mcp_enabled") or not settings.get("mcp_auth_token_hash"):
            raise ValueError("MCP authentication must be configured first")
        with self.connect() as connection:
            connection.execute(
                "INSERT INTO settings(key, value, updated_at) VALUES ('mcp_allowed_domains', ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                (_json(self._validated_mcp_domains(domains)), utc_now()),
            )

    def disable_mcp_access(self) -> None:
        now = utc_now()
        with self.connect() as connection:
            connection.executemany(
                "INSERT INTO settings(key, value, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                [
                    ("mcp_enabled", _json(False), now),
                    ("mcp_auth_token_hash", _json(""), now),
                ],
            )

    def authenticate_mcp(self, token: str) -> bool:
        if not isinstance(token, str) or not 20 <= len(token) <= 256:
            return False
        settings = self.get_settings()
        expected = settings.get("mcp_auth_token_hash", "")
        if not settings.get("mcp_enabled") or not isinstance(expected, str) or len(expected) != 64:
            return False
        supplied = hashlib.sha256(token.encode("utf-8")).hexdigest()
        return hmac.compare_digest(supplied, expected)

    def mcp_access_snapshot(self, *, limit: int = 12) -> dict[str, Any]:
        if not 0 <= limit <= 100:
            raise ValueError("MCP history limit must be between 0 and 100")
        settings = self.get_settings()
        invocations = self.mcp_invocations_snapshot(limit=limit) if limit else []
        return {
            "enabled": bool(settings.get("mcp_enabled")),
            "authentication": "configured" if settings.get("mcp_auth_token_hash") else "not_configured",
            "allowed_domains": settings.get("mcp_allowed_domains", ["private"]),
            "protocol_version": settings.get("mcp_protocol_version", "2025-11-25"),
            "local_only": True,
            "read_only": True,
            "external_transmissions": 0,
            "invocations": invocations,
        }

    def record_mcp_invocation(self, *, transport: str, client_name: str, protocol_version: str,
                              tool_name: str, arguments_summary: dict[str, Any], data_domains: Iterable[str],
                              status: str, result_count: int, error: str | None, started_at: str) -> str:
        if transport not in {"stdio", "http"}:
            raise ValueError("unsupported MCP transport")
        if status not in {"succeeded", "failed", "denied"}:
            raise ValueError("unsupported MCP invocation status")
        invocation_id = _id("mcp")
        with self.connect() as connection:
            connection.execute(
                "INSERT INTO mcp_invocations(id, transport, client_name, protocol_version, tool_name, "
                "arguments_summary, data_domains, status, result_count, error, started_at, finished_at, external_transmission) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)",
                (
                    invocation_id, transport, client_name[:160], protocol_version[:32], tool_name[:160],
                    _json(arguments_summary), _json(self._validated_mcp_domains(data_domains)), status,
                    max(0, int(result_count)), error[:2_000] if error else None, started_at, utc_now(),
                ),
            )
        return invocation_id

    def mcp_invocations_snapshot(self, *, limit: int = 25) -> list[dict[str, Any]]:
        if not 0 <= limit <= 100:
            raise ValueError("MCP history limit must be between 0 and 100")
        if limit == 0:
            return []
        with self.connect(readonly=True) as connection:
            rows = connection.execute(
                "SELECT id, transport, client_name, protocol_version, tool_name, arguments_summary, data_domains, "
                "status, result_count, error, started_at, finished_at, external_transmission "
                "FROM mcp_invocations ORDER BY started_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["arguments_summary"] = json.loads(item["arguments_summary"])
            item["data_domains"] = json.loads(item["data_domains"])
            result.append(item)
        return result

    def observations_by_id(self, observation_ids: Iterable[str], *, max_items: int = 40, max_chars: int = 120_000) -> list[dict[str, Any]]:
        requested = list(dict.fromkeys(observation_ids))
        if not requested:
            raise ValueError("at least one observation id is required")
        if len(requested) > max_items:
            raise ValueError(f"at most {max_items} observations can be processed at once")
        placeholders = ",".join("?" for _ in requested)
        with self.connect(readonly=True) as connection:
            rows = connection.execute(
                f"SELECT id, source_record_id, timestamp, created_at, session_id, text, claim_status "
                f"FROM observations WHERE id IN ({placeholders})",
                requested,
            ).fetchall()
        found = {row["id"]: dict(row) for row in rows}
        if set(found) != set(requested):
            raise ValueError("every observation id must exist")
        ordered = [found[item] for item in requested]
        if sum(len(row["text"]) for row in ordered) > max_chars:
            raise ValueError("selected evidence exceeds the local model input limit")
        return ordered

    def start_model_run(self, *, provider: str, model: str, operation: str, endpoint: str, observation_ids: Iterable[str] = ()) -> str:
        run_id = _id("modelrun")
        with self.connect() as connection:
            connection.execute(
                "INSERT INTO model_runs(id, provider, model, operation, status, local_endpoint, observation_ids, external_transmission, started_at) "
                "VALUES (?, ?, ?, ?, 'running', ?, ?, 0, ?)",
                (run_id, provider, model, operation, endpoint, _json(list(observation_ids)), utc_now()),
            )
        return run_id

    def finish_model_run(self, run_id: str, *, status: str, output: Any = None, error: str | None = None) -> None:
        if status not in {"succeeded", "failed"}:
            raise ValueError("model run status must be succeeded or failed")
        with self.connect() as connection:
            connection.execute(
                "UPDATE model_runs SET status = ?, output_json = ?, error = ?, finished_at = ? WHERE id = ?",
                (status, None if output is None else _json(output), error, utc_now(), run_id),
            )

    def add_ai_summary(self, *, scope_type: str, scope_id: str | None, summary: str, confidence: float,
                       observation_ids: Iterable[str], provider: str, model: str, prompt_version: str, run_id: str) -> str:
        evidence = list(dict.fromkeys(observation_ids))
        self.observations_by_id(evidence)
        summary_id = _id("summary")
        with self.connect() as connection:
            connection.execute(
                "INSERT INTO ai_summaries(id, scope_type, scope_id, summary, confidence, claim_status, "
                "supporting_observation_ids, provider, model, prompt_version, model_run_id, created_at) "
                "VALUES (?, ?, ?, ?, ?, 'inferred', ?, ?, ?, ?, ?, ?)",
                (summary_id, scope_type, scope_id, summary, confidence, _json(evidence), provider, model, prompt_version, run_id, utc_now()),
            )
        return summary_id

    def memory_text(self, memory_type: str, memory_id: str) -> str:
        columns = {
            "observation": ("observations", "text"),
            "episode": ("episodes", "title || '\n' || summary"),
            "entity": ("entities", "canonical_name || '\n' || properties"),
            "signal": ("signals", "statement"),
            "note": ("notes", "title || '\n' || content"),
        }
        if memory_type not in columns:
            raise ValueError("unsupported memory type")
        table, expression = columns[memory_type]
        with self.connect(readonly=True) as connection:
            row = connection.execute(f"SELECT {expression} AS text FROM {table} WHERE id = ?", (memory_id,)).fetchone()
        if row is None:
            raise ValueError("memory record not found")
        return row["text"]

    def store_embedding(self, *, memory_type: str, memory_id: str, provider: str, model: str,
                        vector: list[float], content_hash: str, run_id: str) -> str:
        embedding_id = _id("emb")
        blob = struct.pack(f"<{len(vector)}f", *vector)
        with self.connect() as connection:
            existing = connection.execute(
                "SELECT id FROM embedding_records WHERE memory_type=? AND memory_id=? AND provider=? AND model=?",
                (memory_type, memory_id, provider, model),
            ).fetchone()
            if existing:
                connection.execute(
                    "UPDATE embedding_records SET dimensions=?, vector=?, content_hash=?, model_run_id=?, created_at=? WHERE id=?",
                    (len(vector), blob, content_hash, run_id, utc_now(), existing["id"]),
                )
                return existing["id"]
            connection.execute(
                "INSERT INTO embedding_records(id, memory_type, memory_id, provider, model, dimensions, vector, content_hash, model_run_id, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (embedding_id, memory_type, memory_id, provider, model, len(vector), blob, content_hash, run_id, utc_now()),
            )
        return embedding_id

    def local_ai_snapshot(self, *, limit: int = 12) -> dict[str, Any]:
        settings = self.get_settings()
        with self.connect(readonly=True) as connection:
            runs = [dict(row) for row in connection.execute(
                "SELECT id, provider, model, operation, status, local_endpoint, error, external_transmission, started_at, finished_at "
                "FROM model_runs ORDER BY started_at DESC LIMIT ?", (limit,)
            ).fetchall()]
            counts = {
                "runs": connection.execute("SELECT COUNT(*) FROM model_runs").fetchone()[0],
                "summaries": connection.execute("SELECT COUNT(*) FROM ai_summaries").fetchone()[0],
                "embeddings": connection.execute("SELECT COUNT(*) FROM embedding_records").fetchone()[0],
            }
        return {
            "provider": settings["local_ai_provider"],
            "endpoint": settings["local_ai_endpoint"],
            "generation_model": settings["local_ai_generation_model"],
            "embedding_model": settings["local_ai_embedding_model"],
            "local_only": True,
            "external_transmissions": 0,
            "counts": counts,
            "runs": runs,
        }

    def start_clutch_index_run(self) -> str:
        run_id = _id("indexrun")
        with self.connect() as connection:
            connection.execute(
                "INSERT INTO clutch_index_runs(id, status, started_at) VALUES (?, 'running', ?)",
                (run_id, utc_now()),
            )
        return run_id

    def complete_clutch_index_run(self, run_id: str, entries: list[dict[str, Any]], category_counts: dict[str, int]) -> None:
        now = utc_now()
        with self.connect() as connection:
            run = connection.execute("SELECT status FROM clutch_index_runs WHERE id = ?", (run_id,)).fetchone()
            if run is None or run["status"] != "running":
                raise ValueError("Clutch Index run is not active")
            for entry in entries:
                evidence = list(dict.fromkeys(entry["evidence_ids"]))
                if not evidence:
                    raise ValueError("every Clutch Index entry requires observation evidence")
                placeholders = ",".join("?" for _ in evidence)
                found = connection.execute(
                    f"SELECT COUNT(*) FROM observations WHERE id IN ({placeholders})", evidence
                ).fetchone()[0]
                if found != len(evidence):
                    raise ValueError("Clutch Index evidence must reference existing observations")
                connection.execute(
                    "INSERT INTO clutch_index_entries(id, category, label, summary, confidence, claim_status, "
                    "evidence_observation_ids, generated_at, generation_id, rank, source_type, source_id, metadata) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        _id("idx"), entry["category"], entry["label"], entry["summary"], entry["confidence"],
                        entry["claim_status"], _json(evidence), now, run_id, entry["rank"], entry["source_type"],
                        entry["source_id"], _json(entry["metadata"]),
                    ),
                )
            connection.execute(
                "UPDATE clutch_index_runs SET status='succeeded', entry_count=?, category_counts=?, finished_at=? WHERE id=?",
                (len(entries), _json(category_counts), now, run_id),
            )

    def fail_clutch_index_run(self, run_id: str, error: str) -> None:
        with self.connect() as connection:
            connection.execute(
                "UPDATE clutch_index_runs SET status='failed', error=?, finished_at=? WHERE id=? AND status='running'",
                (error, utc_now(), run_id),
            )

    def clutch_entity_candidates(self) -> list[dict[str, Any]]:
        with self.connect(readonly=True) as connection:
            rows = connection.execute(
                "SELECT e.id, e.type, e.canonical_name, e.confidence, e.claim_status, "
                "COUNT(ee.observation_id) AS evidence_count, "
                "MIN(COALESCE(o.timestamp, o.created_at)) AS first_observed, "
                "MAX(COALESCE(o.timestamp, o.created_at)) AS last_observed, "
                "GROUP_CONCAT(ee.observation_id) AS evidence_ids, "
                "GROUP_CONCAT(DISTINCT sr.owner_scope) AS owner_scopes "
                "FROM entities e JOIN entity_evidence ee ON ee.entity_id=e.id "
                "JOIN observations o ON o.id=ee.observation_id "
                "JOIN source_records sr ON sr.id=o.source_record_id "
                "WHERE e.claim_status != 'contradicted' "
                "GROUP BY e.id ORDER BY evidence_count DESC, last_observed DESC, e.canonical_name"
            ).fetchall()
        return [self._split_aggregates(dict(row)) for row in rows]

    def clutch_signal_candidates(self) -> list[dict[str, Any]]:
        with self.connect(readonly=True) as connection:
            rows = connection.execute(
                "SELECT s.*, GROUP_CONCAT(DISTINCT sr.owner_scope) AS owner_scopes "
                "FROM signals s JOIN json_each(s.supporting_observation_ids) evidence "
                "JOIN observations o ON o.id=evidence.value JOIN source_records sr ON sr.id=o.source_record_id "
                "WHERE s.status IN ('inferred', 'user_confirmed') "
                "AND NOT EXISTS (SELECT 1 FROM signal_evolution evolution WHERE evolution.from_signal_id=s.id) "
                "GROUP BY s.id "
                "ORDER BY s.confidence DESC, s.evidence_count DESC, s.last_observed DESC"
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["evidence_ids"] = json.loads(item["supporting_observation_ids"])
            item["owner_scopes"] = sorted(set(filter(None, (item.get("owner_scopes") or "").split(","))))
            result.append(item)
        return result

    def clutch_note_candidates(self) -> list[dict[str, Any]]:
        with self.connect(readonly=True) as connection:
            rows = connection.execute(
                "SELECT n.id, n.type, n.title, n.content, n.state, "
                "GROUP_CONCAT(o.id) AS evidence_ids, GROUP_CONCAT(DISTINCT sr.owner_scope) AS owner_scopes "
                "FROM notes n LEFT JOIN observations o ON o.source_record_id=n.source_record_id "
                "LEFT JOIN source_records sr ON sr.id=o.source_record_id "
                "WHERE n.state='active' GROUP BY n.id ORDER BY n.updated_at DESC, n.title"
            ).fetchall()
        return [self._split_aggregates(dict(row)) for row in rows]

    def clutch_recent_episodes(self, limit: int) -> list[dict[str, Any]]:
        with self.connect(readonly=True) as connection:
            rows = connection.execute(
                "SELECT e.id, e.title, e.summary, e.timestamp, e.session_id, e.confidence, e.claim_status, "
                "sr.connector_id, sr.source_type AS record_source_type, sr.owner_scope, "
                "GROUP_CONCAT(o.id) AS evidence_ids "
                "FROM episodes e JOIN source_records sr ON sr.id=e.source_record_id "
                "JOIN observations o ON o.source_record_id=e.source_record_id "
                "AND (e.session_id IS NULL OR o.session_id=e.session_id) "
                "GROUP BY e.id ORDER BY COALESCE(e.timestamp, e.created_at) DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [self._split_aggregates(dict(row)) for row in rows]

    @staticmethod
    def _split_aggregates(item: dict[str, Any]) -> dict[str, Any]:
        item["evidence_ids"] = list(dict.fromkeys(filter(None, (item.get("evidence_ids") or "").split(","))))
        item["owner_scopes"] = sorted(set(filter(None, (item.get("owner_scopes") or "").split(","))))
        return item

    def clutch_index_snapshot(self, *, category: str | None, owner_scope: str | None,
                              claim_status: str | None, limit: int) -> dict[str, Any]:
        with self.connect(readonly=True) as connection:
            run = connection.execute(
                "SELECT id, entry_count, category_counts, started_at, finished_at FROM clutch_index_runs "
                "WHERE status='succeeded' ORDER BY finished_at DESC LIMIT 1"
            ).fetchone()
            history = [dict(row) for row in connection.execute(
                "SELECT id, status, entry_count, category_counts, error, started_at, finished_at "
                "FROM clutch_index_runs ORDER BY started_at DESC LIMIT 12"
            ).fetchall()]
            if run is None:
                return {"generated": False, "generation": None, "entries": [], "history": history}
            clauses = ["generation_id = ?"]
            values: list[Any] = [run["id"]]
            if category:
                clauses.append("category = ?")
                values.append(category)
            if claim_status:
                clauses.append("claim_status = ?")
                values.append(claim_status)
            rows = connection.execute(
                "SELECT id, category, label, summary, confidence, claim_status, evidence_observation_ids, "
                "generated_at, generation_id, rank, source_type, source_id, metadata "
                "FROM clutch_index_entries WHERE " + " AND ".join(clauses) + " ORDER BY category, rank, label",
                values,
            ).fetchall()
        entries: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            item["evidence_observation_ids"] = json.loads(item["evidence_observation_ids"])
            item["metadata"] = json.loads(item["metadata"])
            if owner_scope and owner_scope not in item["metadata"].get("owner_scopes", []):
                continue
            entries.append(item)
            if len(entries) >= limit:
                break
        for item in history:
            item["category_counts"] = json.loads(item["category_counts"])
        return {
            "generated": True,
            "generation": {
                "id": run["id"], "entry_count": run["entry_count"],
                "category_counts": json.loads(run["category_counts"]),
                "started_at": run["started_at"], "finished_at": run["finished_at"],
            },
            "entries": entries,
            "history": history,
        }

    def clutch_index_evidence(self, entry_id: str) -> dict[str, Any] | None:
        with self.connect(readonly=True) as connection:
            entry = connection.execute(
                "SELECT id, category, label, summary, confidence, claim_status, evidence_observation_ids, "
                "generated_at, generation_id, source_type, source_id, metadata "
                "FROM clutch_index_entries WHERE id=?", (entry_id,)
            ).fetchone()
            if entry is None:
                return None
            evidence_ids = json.loads(entry["evidence_observation_ids"])
            placeholders = ",".join("?" for _ in evidence_ids)
            rows = connection.execute(
                f"SELECT o.id, o.text, o.timestamp, o.created_at, o.session_id, o.claim_status, "
                f"sr.id AS source_record_id, sr.connector_id, sr.source_type, sr.source_uri, sr.owner_scope, sr.local_evidence_path "
                f"FROM observations o JOIN source_records sr ON sr.id=o.source_record_id "
                f"WHERE o.id IN ({placeholders}) ORDER BY COALESCE(o.timestamp, o.created_at) DESC",
                evidence_ids,
            ).fetchall()
        payload = dict(entry)
        payload["evidence_observation_ids"] = evidence_ids
        payload["metadata"] = json.loads(payload["metadata"])
        payload["evidence"] = [dict(row) for row in rows]
        return payload

    def observation_ids_for_memory(self, memory_type: str, memory_id: str, *, limit: int = 20) -> list[str]:
        if not 1 <= limit <= 100:
            raise ValueError("observation evidence limit must be between 1 and 100")
        with self.connect(readonly=True) as connection:
            if memory_type == "observation":
                row = connection.execute("SELECT id FROM observations WHERE id=?", (memory_id,)).fetchone()
                return [row["id"]] if row else []
            if memory_type == "entity":
                rows = connection.execute(
                    "SELECT observation_id FROM entity_evidence WHERE entity_id=? ORDER BY created_at LIMIT ?",
                    (memory_id, limit),
                ).fetchall()
                return [row["observation_id"] for row in rows]
            if memory_type == "signal":
                row = connection.execute("SELECT supporting_observation_ids FROM signals WHERE id=?", (memory_id,)).fetchone()
                return json.loads(row["supporting_observation_ids"])[:limit] if row else []
            if memory_type == "episode":
                episode = connection.execute("SELECT source_record_id, session_id FROM episodes WHERE id=?", (memory_id,)).fetchone()
                if not episode:
                    return []
                rows = connection.execute(
                    "SELECT id FROM observations WHERE source_record_id=? AND (? IS NULL OR session_id=?) "
                    "ORDER BY COALESCE(timestamp, created_at) LIMIT ?",
                    (episode["source_record_id"], episode["session_id"], episode["session_id"], limit),
                ).fetchall()
                return [row["id"] for row in rows]
            if memory_type == "note":
                note = connection.execute("SELECT source_record_id FROM notes WHERE id=?", (memory_id,)).fetchone()
                if not note or not note["source_record_id"]:
                    return []
                rows = connection.execute(
                    "SELECT id FROM observations WHERE source_record_id=? ORDER BY COALESCE(timestamp, created_at) LIMIT ?",
                    (note["source_record_id"], limit),
                ).fetchall()
                return [row["id"] for row in rows]
        raise ValueError("unsupported memory type")

    def start_agent_run(self, *, question: str, provider: str, model: str, max_steps: int, prompt_version: str) -> str:
        run_id = _id("agentrun")
        with self.connect() as connection:
            connection.execute(
                "INSERT INTO agent_runs(id, question, started_at, status, provider, model, max_steps, step_count, citations, prompt_version, external_transmission) "
                "VALUES (?, ?, ?, 'running', ?, ?, ?, 0, '[]', ?, 0)",
                (run_id, question, utc_now(), provider, model, max_steps, prompt_version),
            )
        return run_id

    def add_agent_step(self, run_id: str, step: dict[str, Any]) -> str:
        step_id = _id("agentstep")
        result = step["result"]
        summary = f"{len(result.get('observation_ids', []))} evidence observations; {step.get('new_evidence', 0)} new"
        with self.connect() as connection:
            run = connection.execute("SELECT status, max_steps FROM agent_runs WHERE id=?", (run_id,)).fetchone()
            if not run or run["status"] != "running":
                raise ValueError("agent run is not active")
            if not 1 <= step["step_number"] <= run["max_steps"]:
                raise ValueError("agent step exceeds the run bound")
            connection.execute(
                "INSERT INTO agent_steps(id, agent_run_id, step_number, tool_name, input_summary, result_summary, created_at, "
                "tool_input, tool_result, observation_ids, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'succeeded')",
                (
                    step_id, run_id, step["step_number"], step["tool_name"], str(step.get("reason", ""))[:500],
                    summary, utc_now(), _json(step["arguments"]), _json(result), _json(step["observation_ids"]),
                ),
            )
        return step_id

    def finish_agent_run(self, run_id: str, *, status: str, response: dict[str, Any]) -> None:
        if status not in {"succeeded", "unknown"}:
            raise ValueError("successful agent status must be succeeded or unknown")
        with self.connect() as connection:
            connection.execute(
                "UPDATE agent_runs SET finished_at=?, status=?, answer=?, uncertainty=?, step_count=?, citations=?, answer_json=? "
                "WHERE id=? AND status='running'",
                (
                    utc_now(), status, response["answer"], response["uncertainty"], response["step_count"],
                    _json(response["citations"]), _json(response), run_id,
                ),
            )

    def fail_agent_run(self, run_id: str, error: str, *, step_count: int) -> None:
        with self.connect() as connection:
            connection.execute(
                "UPDATE agent_runs SET finished_at=?, status='failed', uncertainty=?, step_count=? WHERE id=? AND status='running'",
                (utc_now(), error[:2_000], step_count, run_id),
            )

    def agent_runs_snapshot(self, *, limit: int = 25) -> dict[str, Any]:
        if not 1 <= limit <= 100:
            raise ValueError("agent run limit must be between 1 and 100")
        with self.connect(readonly=True) as connection:
            rows = connection.execute(
                "SELECT id, question, started_at, finished_at, status, answer, uncertainty, provider, model, max_steps, "
                "step_count, citations, prompt_version, external_transmission FROM agent_runs ORDER BY started_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        runs = []
        for row in rows:
            item = dict(row)
            item["citations"] = json.loads(item["citations"])
            runs.append(item)
        return {"local_only": True, "read_only_tools": True, "max_steps": 8, "runs": runs}

    def agent_run_detail(self, run_id: str) -> dict[str, Any] | None:
        with self.connect(readonly=True) as connection:
            run = connection.execute(
                "SELECT id, question, started_at, finished_at, status, answer, uncertainty, provider, model, max_steps, "
                "step_count, citations, answer_json, prompt_version, external_transmission FROM agent_runs WHERE id=?",
                (run_id,),
            ).fetchone()
            if not run:
                return None
            steps = connection.execute(
                "SELECT id, step_number, tool_name, input_summary, result_summary, created_at, tool_input, tool_result, observation_ids, status "
                "FROM agent_steps WHERE agent_run_id=? ORDER BY step_number", (run_id,)
            ).fetchall()
            citations = json.loads(run["citations"])
            citation_ids = list(dict.fromkeys(item["observation_id"] for item in citations))
            citation_evidence: list[dict[str, Any]] = []
            if citation_ids:
                placeholders = ",".join("?" for _ in citation_ids)
                citation_evidence = [dict(row) for row in connection.execute(
                    f"SELECT o.id, o.text, o.timestamp, o.created_at, o.session_id, o.claim_status, "
                    f"sr.id AS source_record_id, sr.connector_id, sr.source_type, sr.source_uri, sr.owner_scope, sr.local_evidence_path "
                    f"FROM observations o JOIN source_records sr ON sr.id=o.source_record_id WHERE o.id IN ({placeholders})",
                    citation_ids,
                ).fetchall()]
        payload = dict(run)
        payload["citations"] = citations
        payload["answer_json"] = json.loads(payload["answer_json"]) if payload["answer_json"] else None
        payload["steps"] = []
        for row in steps:
            item = dict(row)
            item["tool_input"] = json.loads(item["tool_input"])
            item["tool_result"] = json.loads(item["tool_result"])
            item["observation_ids"] = json.loads(item["observation_ids"])
            payload["steps"].append(item)
        payload["citation_evidence"] = citation_evidence
        return payload

    def stats(self) -> dict[str, int]:
        tables = ("source_records", "observations", "episodes", "entities", "signals", "notes", "edges")
        with self.connect(readonly=True) as connection:
            return {
                table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                for table in tables
            }

    def recent_activity(self, limit: int = 8) -> list[dict[str, Any]]:
        with self.connect(readonly=True) as connection:
            rows = connection.execute(
                "SELECT 'observation' AS kind, id, substr(text, 1, 140) AS title, created_at FROM observations "
                "UNION ALL SELECT 'episode', id, title, created_at FROM episodes "
                "UNION ALL SELECT 'entity', id, canonical_name, created_at FROM entities "
                "UNION ALL SELECT 'signal', id, statement, created_at FROM signals "
                "UNION ALL SELECT 'note', id, title, created_at FROM notes "
                "ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(row) for row in rows]

    def search_observations(self, query: str, limit: int = 20) -> list[dict[str, Any]]:
        with self.connect(readonly=True) as connection:
            rows = connection.execute(
                "SELECT o.id, o.text, o.timestamp, o.created_at, o.session_id, o.claim_status, o.source_record_id, bm25(observations_fts) AS score "
                "FROM observations_fts JOIN observations o ON o.rowid = observations_fts.rowid "
                "WHERE observations_fts MATCH ? ORDER BY score LIMIT ?",
                (query, limit),
            ).fetchall()
            return [dict(row) for row in rows]

    def privacy_snapshot(self) -> dict[str, Any]:
        settings = self.get_settings()
        with self.connect(readonly=True) as connection:
            offline = connection.execute(
                "SELECT COUNT(*) FROM connectors WHERE network_required = 0"
            ).fetchone()[0]
            network_enabled = connection.execute(
                "SELECT COUNT(*) FROM plugins WHERE network_required = 1 AND enabled = 1"
            ).fetchone()[0]
            network_events = connection.execute("SELECT COUNT(*) FROM network_events").fetchone()[0]
        return {
            "storage_location": "local",
            "database_path": str(self.path),
            "ai_inference": settings["ai_inference"],
            "embedding_generation": settings["embedding_generation"],
            "brainclutch_cloud": settings["brainclutch_cloud"],
            "telemetry": settings["telemetry"],
            "network_mode": settings["network_mode"],
            "network_collectors_enabled": network_enabled,
            "offline_connectors": offline,
            "source_write_capability": settings["source_write_capability"],
            "network_events": network_events,
            "mcp": self.mcp_access_snapshot(limit=0),
        }
