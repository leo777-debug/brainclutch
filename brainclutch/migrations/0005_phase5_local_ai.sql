PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS model_runs (
    id TEXT PRIMARY KEY,
    provider TEXT NOT NULL CHECK (provider IN ('ollama', 'openai-compatible')),
    model TEXT NOT NULL,
    operation TEXT NOT NULL CHECK (operation IN ('health', 'summarize', 'extract', 'embed')),
    status TEXT NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
    local_endpoint TEXT NOT NULL,
    observation_ids TEXT NOT NULL DEFAULT '[]',
    output_json TEXT,
    error TEXT,
    external_transmission INTEGER NOT NULL DEFAULT 0 CHECK (external_transmission = 0),
    started_at TEXT NOT NULL,
    finished_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_model_runs_started_at ON model_runs(started_at DESC);

CREATE TABLE IF NOT EXISTS ai_summaries (
    id TEXT PRIMARY KEY,
    scope_type TEXT NOT NULL,
    scope_id TEXT,
    summary TEXT NOT NULL,
    confidence REAL NOT NULL CHECK (confidence BETWEEN 0 AND 1),
    claim_status TEXT NOT NULL DEFAULT 'inferred' CHECK (claim_status = 'inferred'),
    supporting_observation_ids TEXT NOT NULL,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    model_run_id TEXT NOT NULL REFERENCES model_runs(id),
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_ai_summaries_created_at ON ai_summaries(created_at DESC);

CREATE TRIGGER IF NOT EXISTS ai_summaries_no_update
BEFORE UPDATE ON ai_summaries BEGIN SELECT RAISE(ABORT, 'ai summaries are append-only'); END;

CREATE TRIGGER IF NOT EXISTS ai_summaries_no_delete
BEFORE DELETE ON ai_summaries BEGIN SELECT RAISE(ABORT, 'ai summaries are append-only'); END;

CREATE TABLE IF NOT EXISTS embedding_records (
    id TEXT PRIMARY KEY,
    memory_type TEXT NOT NULL CHECK (memory_type IN ('observation', 'episode', 'entity', 'signal', 'note')),
    memory_id TEXT NOT NULL,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    dimensions INTEGER NOT NULL CHECK (dimensions BETWEEN 1 AND 65536),
    vector BLOB NOT NULL,
    content_hash TEXT NOT NULL,
    model_run_id TEXT NOT NULL REFERENCES model_runs(id),
    created_at TEXT NOT NULL,
    UNIQUE(memory_type, memory_id, provider, model)
);

CREATE INDEX IF NOT EXISTS idx_embeddings_memory ON embedding_records(memory_type, memory_id);
