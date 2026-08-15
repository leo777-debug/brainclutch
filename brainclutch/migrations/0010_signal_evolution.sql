CREATE TABLE IF NOT EXISTS signal_evolution (
    id TEXT PRIMARY KEY,
    from_signal_id TEXT NOT NULL REFERENCES signals(id),
    relationship TEXT NOT NULL DEFAULT 'EVOLVED_TO' CHECK (relationship = 'EVOLVED_TO'),
    to_signal_id TEXT NOT NULL REFERENCES signals(id),
    created_at TEXT NOT NULL,
    CHECK (from_signal_id <> to_signal_id)
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_signal_evolution_from
ON signal_evolution(from_signal_id);

CREATE UNIQUE INDEX IF NOT EXISTS idx_signal_evolution_to
ON signal_evolution(to_signal_id);

CREATE TRIGGER IF NOT EXISTS signals_no_update
BEFORE UPDATE ON signals
BEGIN SELECT RAISE(ABORT, 'signals are immutable; append an EVOLVED_TO successor'); END;

CREATE TRIGGER IF NOT EXISTS signals_no_delete
BEFORE DELETE ON signals
BEGIN SELECT RAISE(ABORT, 'signals are immutable'); END;

CREATE TRIGGER IF NOT EXISTS signal_evolution_no_update
BEFORE UPDATE ON signal_evolution
BEGIN SELECT RAISE(ABORT, 'signal evolution history is append-only'); END;

CREATE TRIGGER IF NOT EXISTS signal_evolution_no_delete
BEFORE DELETE ON signal_evolution
BEGIN SELECT RAISE(ABORT, 'signal evolution history is append-only'); END;
