INSERT OR IGNORE INTO connectors
(id, name, version, network_required, filesystem_read, filesystem_write, network, external_modify, enabled, created_at)
VALUES
('local-files', 'Local Files', '1.0.0', 0, 1, 0, 0, 0, 1, strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
('obsidian', 'Obsidian Vault', '1.0.0', 0, 1, 0, 0, 0, 1, strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
('chatgpt-export', 'ChatGPT Export', '1.0.0', 0, 1, 0, 0, 0, 1, strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
('generic-ai-transcript', 'Generic AI Transcript', '1.0.0', 0, 1, 0, 0, 0, 1, strftime('%Y-%m-%dT%H:%M:%fZ', 'now'));

CREATE INDEX IF NOT EXISTS idx_source_records_connector
ON source_records(connector_id, collected_at);

CREATE INDEX IF NOT EXISTS idx_connector_runs_connector_started
ON connector_runs(connector_id, started_at);
