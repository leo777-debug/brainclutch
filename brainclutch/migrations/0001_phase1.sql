PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS schema_migrations (
    version TEXT PRIMARY KEY,
    applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS connectors (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    version TEXT NOT NULL,
    network_required INTEGER NOT NULL DEFAULT 0 CHECK (network_required IN (0, 1)),
    filesystem_read INTEGER NOT NULL DEFAULT 1 CHECK (filesystem_read IN (0, 1)),
    filesystem_write INTEGER NOT NULL DEFAULT 0 CHECK (filesystem_write = 0),
    network INTEGER NOT NULL DEFAULT 0 CHECK (network IN (0, 1)),
    external_modify INTEGER NOT NULL DEFAULT 0 CHECK (external_modify = 0),
    enabled INTEGER NOT NULL DEFAULT 0 CHECK (enabled IN (0, 1)),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS source_records (
    id TEXT PRIMARY KEY,
    connector_id TEXT NOT NULL REFERENCES connectors(id),
    source_type TEXT NOT NULL,
    source_uri TEXT NOT NULL,
    external_id TEXT,
    original_timestamp TEXT,
    collected_at TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    raw_metadata TEXT NOT NULL DEFAULT '{}',
    local_evidence_path TEXT,
    owner_scope TEXT NOT NULL CHECK (owner_scope IN ('private', 'public', 'algorithmic')),
    permission_scope TEXT NOT NULL DEFAULT 'read_only' CHECK (permission_scope = 'read_only'),
    network_origin INTEGER NOT NULL DEFAULT 0 CHECK (network_origin IN (0, 1))
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_source_records_identity
ON source_records(connector_id, source_uri, content_hash);
CREATE INDEX IF NOT EXISTS idx_source_records_collected_at
ON source_records(collected_at);

CREATE TABLE IF NOT EXISTS observations (
    id TEXT PRIMARY KEY,
    source_record_id TEXT NOT NULL REFERENCES source_records(id),
    timestamp TEXT,
    text TEXT NOT NULL,
    structured_metadata TEXT NOT NULL DEFAULT '{}',
    entity_mentions TEXT NOT NULL DEFAULT '[]',
    importance REAL NOT NULL DEFAULT 0.5 CHECK (importance BETWEEN 0 AND 1),
    session_id TEXT,
    claim_status TEXT NOT NULL DEFAULT 'observed' CHECK (claim_status IN ('observed', 'inferred', 'user_confirmed', 'contradicted', 'unknown')),
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_observations_source_record
ON observations(source_record_id);
CREATE INDEX IF NOT EXISTS idx_observations_timestamp
ON observations(timestamp);

CREATE VIRTUAL TABLE IF NOT EXISTS observations_fts USING fts5(
    text,
    content='observations',
    content_rowid='rowid',
    tokenize='unicode61'
);

CREATE TRIGGER IF NOT EXISTS observations_fts_insert AFTER INSERT ON observations BEGIN
    INSERT INTO observations_fts(rowid, text) VALUES (new.rowid, new.text);
END;

CREATE TABLE IF NOT EXISTS episodes (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    summary TEXT NOT NULL,
    timestamp TEXT,
    source_record_id TEXT NOT NULL REFERENCES source_records(id),
    session_id TEXT,
    created_at TEXT NOT NULL,
    confidence REAL NOT NULL CHECK (confidence BETWEEN 0 AND 1),
    metadata TEXT NOT NULL DEFAULT '{}',
    claim_status TEXT NOT NULL DEFAULT 'observed' CHECK (claim_status IN ('observed', 'inferred', 'user_confirmed', 'contradicted', 'unknown'))
);

CREATE INDEX IF NOT EXISTS idx_episodes_timestamp ON episodes(timestamp);
CREATE INDEX IF NOT EXISTS idx_episodes_session ON episodes(session_id);

CREATE TABLE IF NOT EXISTS entities (
    id TEXT PRIMARY KEY,
    type TEXT NOT NULL,
    canonical_name TEXT NOT NULL,
    aliases TEXT NOT NULL DEFAULT '[]',
    properties TEXT NOT NULL DEFAULT '{}',
    confidence REAL NOT NULL CHECK (confidence BETWEEN 0 AND 1),
    claim_status TEXT NOT NULL DEFAULT 'observed' CHECK (claim_status IN ('observed', 'inferred', 'user_confirmed', 'contradicted', 'unknown')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_entities_type_name
ON entities(type, canonical_name);

CREATE TABLE IF NOT EXISTS entity_evidence (
    entity_id TEXT NOT NULL REFERENCES entities(id),
    observation_id TEXT NOT NULL REFERENCES observations(id),
    created_at TEXT NOT NULL,
    PRIMARY KEY (entity_id, observation_id)
);

CREATE TABLE IF NOT EXISTS signals (
    id TEXT PRIMARY KEY,
    type TEXT NOT NULL,
    statement TEXT NOT NULL,
    confidence REAL NOT NULL CHECK (confidence BETWEEN 0 AND 1),
    first_observed TEXT NOT NULL,
    last_observed TEXT NOT NULL,
    evidence_count INTEGER NOT NULL CHECK (evidence_count > 0),
    status TEXT NOT NULL CHECK (status IN ('inferred', 'user_confirmed', 'contradicted', 'superseded')),
    supporting_observation_ids TEXT NOT NULL,
    inference_method TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS notes (
    id TEXT PRIMARY KEY,
    type TEXT NOT NULL,
    title TEXT NOT NULL,
    content TEXT NOT NULL DEFAULT '',
    state TEXT NOT NULL CHECK (state IN ('active', 'paused', 'completed', 'abandoned')),
    source_record_id TEXT REFERENCES source_records(id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS edges (
    id TEXT PRIMARY KEY,
    from_entity_id TEXT NOT NULL REFERENCES entities(id),
    relationship TEXT NOT NULL,
    to_entity_id TEXT NOT NULL REFERENCES entities(id),
    confidence REAL NOT NULL CHECK (confidence BETWEEN 0 AND 1),
    claim_status TEXT NOT NULL DEFAULT 'observed' CHECK (claim_status IN ('observed', 'inferred', 'user_confirmed', 'contradicted', 'unknown')),
    properties TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    CHECK (from_entity_id <> to_entity_id)
);

CREATE INDEX IF NOT EXISTS idx_edges_from ON edges(from_entity_id);
CREATE INDEX IF NOT EXISTS idx_edges_to ON edges(to_entity_id);

CREATE TABLE IF NOT EXISTS edge_evidence (
    edge_id TEXT NOT NULL REFERENCES edges(id),
    observation_id TEXT NOT NULL REFERENCES observations(id),
    created_at TEXT NOT NULL,
    PRIMARY KEY (edge_id, observation_id)
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS connector_runs (
    id TEXT PRIMARY KEY,
    connector_id TEXT NOT NULL REFERENCES connectors(id),
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
    records_created INTEGER NOT NULL DEFAULT 0,
    error TEXT
);

CREATE TABLE IF NOT EXISTS plugins (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    version TEXT NOT NULL,
    network_required INTEGER NOT NULL CHECK (network_required IN (0, 1)),
    enabled INTEGER NOT NULL DEFAULT 0 CHECK (enabled IN (0, 1)),
    manifest TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS plugin_runs (
    id TEXT PRIMARY KEY,
    plugin_id TEXT NOT NULL REFERENCES plugins(id),
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL CHECK (status IN ('running', 'succeeded', 'failed', 'denied')),
    error TEXT
);

CREATE TABLE IF NOT EXISTS agent_runs (
    id TEXT PRIMARY KEY,
    question TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL CHECK (status IN ('running', 'succeeded', 'failed', 'unknown')),
    answer TEXT,
    uncertainty TEXT
);

CREATE TABLE IF NOT EXISTS agent_steps (
    id TEXT PRIMARY KEY,
    agent_run_id TEXT NOT NULL REFERENCES agent_runs(id),
    step_number INTEGER NOT NULL CHECK (step_number BETWEEN 1 AND 8),
    tool_name TEXT NOT NULL,
    input_summary TEXT NOT NULL,
    result_summary TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (agent_run_id, step_number)
);

CREATE TABLE IF NOT EXISTS clutch_index_entries (
    id TEXT PRIMARY KEY,
    category TEXT NOT NULL,
    label TEXT NOT NULL,
    summary TEXT NOT NULL,
    confidence REAL NOT NULL CHECK (confidence BETWEEN 0 AND 1),
    claim_status TEXT NOT NULL CHECK (claim_status IN ('observed', 'inferred', 'user_confirmed', 'contradicted', 'unknown')),
    evidence_observation_ids TEXT NOT NULL,
    generated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS network_events (
    id TEXT PRIMARY KEY,
    plugin_id TEXT,
    destination TEXT NOT NULL,
    purpose TEXT NOT NULL,
    input_category TEXT NOT NULL,
    occurred_at TEXT NOT NULL
);

CREATE TRIGGER IF NOT EXISTS source_records_no_update
BEFORE UPDATE ON source_records
BEGIN SELECT RAISE(ABORT, 'source_records are immutable'); END;

CREATE TRIGGER IF NOT EXISTS source_records_no_delete
BEFORE DELETE ON source_records
BEGIN SELECT RAISE(ABORT, 'source_records are immutable'); END;

CREATE TRIGGER IF NOT EXISTS observations_no_update
BEFORE UPDATE ON observations
BEGIN SELECT RAISE(ABORT, 'observations are append-only'); END;

CREATE TRIGGER IF NOT EXISTS observations_no_delete
BEFORE DELETE ON observations
BEGIN SELECT RAISE(ABORT, 'observations are append-only'); END;

CREATE TRIGGER IF NOT EXISTS episodes_no_update
BEFORE UPDATE ON episodes
BEGIN SELECT RAISE(ABORT, 'episodes are append-only'); END;

CREATE TRIGGER IF NOT EXISTS episodes_no_delete
BEFORE DELETE ON episodes
BEGIN SELECT RAISE(ABORT, 'episodes are append-only'); END;
