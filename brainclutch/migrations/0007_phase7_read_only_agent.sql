PRAGMA foreign_keys = ON;

ALTER TABLE agent_runs ADD COLUMN provider TEXT;
ALTER TABLE agent_runs ADD COLUMN model TEXT;
ALTER TABLE agent_runs ADD COLUMN max_steps INTEGER NOT NULL DEFAULT 8 CHECK (max_steps BETWEEN 1 AND 8);
ALTER TABLE agent_runs ADD COLUMN step_count INTEGER NOT NULL DEFAULT 0 CHECK (step_count BETWEEN 0 AND 8);
ALTER TABLE agent_runs ADD COLUMN citations TEXT NOT NULL DEFAULT '[]';
ALTER TABLE agent_runs ADD COLUMN answer_json TEXT;
ALTER TABLE agent_runs ADD COLUMN prompt_version TEXT;
ALTER TABLE agent_runs ADD COLUMN external_transmission INTEGER NOT NULL DEFAULT 0 CHECK (external_transmission = 0);

ALTER TABLE agent_steps ADD COLUMN tool_input TEXT NOT NULL DEFAULT '{}';
ALTER TABLE agent_steps ADD COLUMN tool_result TEXT NOT NULL DEFAULT '{}';
ALTER TABLE agent_steps ADD COLUMN observation_ids TEXT NOT NULL DEFAULT '[]';
ALTER TABLE agent_steps ADD COLUMN status TEXT NOT NULL DEFAULT 'succeeded' CHECK (status IN ('succeeded', 'failed'));

CREATE INDEX IF NOT EXISTS idx_agent_runs_started_status
ON agent_runs(started_at DESC, status);

CREATE INDEX IF NOT EXISTS idx_agent_steps_run_number
ON agent_steps(agent_run_id, step_number);

CREATE TRIGGER IF NOT EXISTS agent_runs_terminal_no_update
BEFORE UPDATE ON agent_runs
WHEN OLD.status != 'running' OR NEW.status NOT IN ('succeeded', 'failed', 'unknown')
BEGIN SELECT RAISE(ABORT, 'completed agent runs are immutable'); END;

CREATE TRIGGER IF NOT EXISTS agent_runs_no_delete
BEFORE DELETE ON agent_runs
BEGIN SELECT RAISE(ABORT, 'agent run history is immutable'); END;

CREATE TRIGGER IF NOT EXISTS agent_steps_no_update
BEFORE UPDATE ON agent_steps
BEGIN SELECT RAISE(ABORT, 'agent steps are append-only'); END;

CREATE TRIGGER IF NOT EXISTS agent_steps_no_delete
BEFORE DELETE ON agent_steps
BEGIN SELECT RAISE(ABORT, 'agent steps are append-only'); END;
