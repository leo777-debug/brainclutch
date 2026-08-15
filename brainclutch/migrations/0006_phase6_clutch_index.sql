PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS clutch_index_runs (
    id TEXT PRIMARY KEY,
    status TEXT NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
    entry_count INTEGER NOT NULL DEFAULT 0 CHECK (entry_count >= 0),
    category_counts TEXT NOT NULL DEFAULT '{}',
    error TEXT,
    started_at TEXT NOT NULL,
    finished_at TEXT
);

ALTER TABLE clutch_index_entries ADD COLUMN generation_id TEXT NOT NULL DEFAULT 'legacy';
ALTER TABLE clutch_index_entries ADD COLUMN rank INTEGER NOT NULL DEFAULT 0 CHECK (rank >= 0);
ALTER TABLE clutch_index_entries ADD COLUMN source_type TEXT;
ALTER TABLE clutch_index_entries ADD COLUMN source_id TEXT;
ALTER TABLE clutch_index_entries ADD COLUMN metadata TEXT NOT NULL DEFAULT '{}';

CREATE INDEX IF NOT EXISTS idx_clutch_index_generation_category_rank
ON clutch_index_entries(generation_id, category, rank);

CREATE INDEX IF NOT EXISTS idx_clutch_index_source
ON clutch_index_entries(source_type, source_id);

CREATE INDEX IF NOT EXISTS idx_clutch_index_runs_status_finished
ON clutch_index_runs(status, finished_at DESC);

CREATE TRIGGER IF NOT EXISTS clutch_index_entries_no_update
BEFORE UPDATE ON clutch_index_entries
BEGIN SELECT RAISE(ABORT, 'clutch index generations are immutable'); END;

CREATE TRIGGER IF NOT EXISTS clutch_index_entries_no_delete
BEFORE DELETE ON clutch_index_entries
BEGIN SELECT RAISE(ABORT, 'clutch index generations are immutable'); END;

CREATE TRIGGER IF NOT EXISTS clutch_index_runs_terminal_no_update
BEFORE UPDATE ON clutch_index_runs
WHEN OLD.status != 'running' OR NEW.status NOT IN ('succeeded', 'failed')
BEGIN SELECT RAISE(ABORT, 'completed Clutch Index runs are immutable'); END;

CREATE TRIGGER IF NOT EXISTS clutch_index_runs_no_delete
BEFORE DELETE ON clutch_index_runs
BEGIN SELECT RAISE(ABORT, 'Clutch Index run history is immutable'); END;
