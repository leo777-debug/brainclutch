PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS mcp_invocations (
    id TEXT PRIMARY KEY,
    transport TEXT NOT NULL CHECK (transport IN ('stdio', 'http')),
    client_name TEXT NOT NULL,
    protocol_version TEXT NOT NULL,
    tool_name TEXT NOT NULL,
    arguments_summary TEXT NOT NULL DEFAULT '{}',
    data_domains TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL CHECK (status IN ('succeeded', 'failed', 'denied')),
    result_count INTEGER NOT NULL DEFAULT 0 CHECK (result_count >= 0),
    error TEXT,
    started_at TEXT NOT NULL,
    finished_at TEXT NOT NULL,
    external_transmission INTEGER NOT NULL DEFAULT 0 CHECK (external_transmission = 0)
);

CREATE INDEX IF NOT EXISTS idx_mcp_invocations_started_status
ON mcp_invocations(started_at DESC, status);

CREATE TRIGGER IF NOT EXISTS mcp_invocations_no_update
BEFORE UPDATE ON mcp_invocations
BEGIN SELECT RAISE(ABORT, 'MCP invocation history is append-only'); END;

CREATE TRIGGER IF NOT EXISTS mcp_invocations_no_delete
BEFORE DELETE ON mcp_invocations
BEGIN SELECT RAISE(ABORT, 'MCP invocation history is append-only'); END;

INSERT OR IGNORE INTO settings(key, value, updated_at)
VALUES ('mcp_enabled', 'false', strftime('%Y-%m-%dT%H:%M:%fZ', 'now'));

INSERT OR IGNORE INTO settings(key, value, updated_at)
VALUES ('mcp_auth_token_hash', '""', strftime('%Y-%m-%dT%H:%M:%fZ', 'now'));

INSERT OR IGNORE INTO settings(key, value, updated_at)
VALUES ('mcp_allowed_domains', '["private"]', strftime('%Y-%m-%dT%H:%M:%fZ', 'now'));

INSERT OR IGNORE INTO settings(key, value, updated_at)
VALUES ('mcp_protocol_version', '"2025-11-25"', strftime('%Y-%m-%dT%H:%M:%fZ', 'now'));
