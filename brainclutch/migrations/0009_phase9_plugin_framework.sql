PRAGMA foreign_keys = ON;

ALTER TABLE plugins ADD COLUMN plugin_type TEXT NOT NULL DEFAULT 'osint' CHECK (plugin_type IN ('osint', 'research'));
ALTER TABLE plugins ADD COLUMN adapter_id TEXT NOT NULL DEFAULT '';
ALTER TABLE plugins ADD COLUMN manifest_version TEXT NOT NULL DEFAULT 'brainclutch-plugin-v1';
ALTER TABLE plugins ADD COLUMN permissions TEXT NOT NULL DEFAULT '{}';
ALTER TABLE plugins ADD COLUMN inputs TEXT NOT NULL DEFAULT '[]';
ALTER TABLE plugins ADD COLUMN output_schema TEXT NOT NULL DEFAULT 'brainclutch-evidence-v1';
ALTER TABLE plugins ADD COLUMN license_spdx TEXT NOT NULL DEFAULT 'NOASSERTION';
ALTER TABLE plugins ADD COLUMN manifest_hash TEXT NOT NULL DEFAULT '';
ALTER TABLE plugins ADD COLUMN updated_at TEXT;

ALTER TABLE plugin_runs ADD COLUMN input_summary TEXT NOT NULL DEFAULT '{}';
ALTER TABLE plugin_runs ADD COLUMN permission_snapshot TEXT NOT NULL DEFAULT '{}';
ALTER TABLE plugin_runs ADD COLUMN network_access INTEGER NOT NULL DEFAULT 0 CHECK (network_access IN (0, 1));
ALTER TABLE plugin_runs ADD COLUMN result_count INTEGER NOT NULL DEFAULT 0 CHECK (result_count >= 0);
ALTER TABLE plugin_runs ADD COLUMN output_summary TEXT NOT NULL DEFAULT '{}';
ALTER TABLE plugin_runs ADD COLUMN external_transmission INTEGER NOT NULL DEFAULT 0 CHECK (external_transmission IN (0, 1));

ALTER TABLE network_events ADD COLUMN plugin_run_id TEXT REFERENCES plugin_runs(id);
ALTER TABLE network_events ADD COLUMN status TEXT NOT NULL DEFAULT 'succeeded' CHECK (status IN ('attempted', 'succeeded', 'failed', 'denied'));
ALTER TABLE network_events ADD COLUMN data_sent TEXT NOT NULL DEFAULT '{}';
ALTER TABLE network_events ADD COLUMN results_stored INTEGER NOT NULL DEFAULT 0 CHECK (results_stored >= 0);

CREATE TABLE IF NOT EXISTS plugin_permission_events (
    id TEXT PRIMARY KEY,
    plugin_id TEXT NOT NULL REFERENCES plugins(id),
    action TEXT NOT NULL CHECK (action IN ('granted', 'revoked')),
    permissions TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_plugin_runs_started_status
ON plugin_runs(started_at DESC, status);

CREATE INDEX IF NOT EXISTS idx_plugin_permission_latest
ON plugin_permission_events(plugin_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_network_events_occurred_plugin
ON network_events(occurred_at DESC, plugin_id);

CREATE TRIGGER IF NOT EXISTS plugins_manifest_immutable
BEFORE UPDATE ON plugins
WHEN OLD.manifest IS NOT NEW.manifest
  OR OLD.manifest_hash IS NOT NEW.manifest_hash
  OR OLD.adapter_id IS NOT NEW.adapter_id
  OR OLD.permissions IS NOT NEW.permissions
  OR OLD.inputs IS NOT NEW.inputs
  OR OLD.output_schema IS NOT NEW.output_schema
BEGIN SELECT RAISE(ABORT, 'installed plugin manifests are immutable'); END;

CREATE TRIGGER IF NOT EXISTS plugins_no_delete
BEFORE DELETE ON plugins
BEGIN SELECT RAISE(ABORT, 'installed plugin records cannot be deleted'); END;

CREATE TRIGGER IF NOT EXISTS plugin_permission_events_no_update
BEFORE UPDATE ON plugin_permission_events
BEGIN SELECT RAISE(ABORT, 'plugin permission history is append-only'); END;

CREATE TRIGGER IF NOT EXISTS plugin_permission_events_no_delete
BEFORE DELETE ON plugin_permission_events
BEGIN SELECT RAISE(ABORT, 'plugin permission history is append-only'); END;

CREATE TRIGGER IF NOT EXISTS plugin_runs_terminal_no_update
BEFORE UPDATE ON plugin_runs
WHEN OLD.status != 'running' OR NEW.status NOT IN ('succeeded', 'failed', 'denied')
BEGIN SELECT RAISE(ABORT, 'completed plugin runs are immutable'); END;

CREATE TRIGGER IF NOT EXISTS plugin_runs_no_delete
BEFORE DELETE ON plugin_runs
BEGIN SELECT RAISE(ABORT, 'plugin run history is immutable'); END;

CREATE TRIGGER IF NOT EXISTS network_events_no_update
BEFORE UPDATE ON network_events
BEGIN SELECT RAISE(ABORT, 'network event history is append-only'); END;

CREATE TRIGGER IF NOT EXISTS network_events_no_delete
BEFORE DELETE ON network_events
BEGIN SELECT RAISE(ABORT, 'network event history is append-only'); END;
