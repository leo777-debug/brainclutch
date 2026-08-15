CREATE TRIGGER IF NOT EXISTS signal_evolution_chronology
BEFORE INSERT ON signal_evolution
WHEN (
    SELECT successor.created_at < predecessor.created_at
    FROM signals predecessor, signals successor
    WHERE predecessor.id = NEW.from_signal_id
      AND successor.id = NEW.to_signal_id
)
BEGIN SELECT RAISE(ABORT, 'an evolved Signal cannot predate its predecessor'); END;

CREATE TRIGGER IF NOT EXISTS signal_evolution_no_cycle
BEFORE INSERT ON signal_evolution
WHEN EXISTS (
    WITH RECURSIVE descendants(id) AS (
        SELECT to_signal_id FROM signal_evolution WHERE from_signal_id = NEW.to_signal_id
        UNION
        SELECT evolution.to_signal_id
        FROM signal_evolution evolution
        JOIN descendants ON evolution.from_signal_id = descendants.id
    )
    SELECT 1 FROM descendants WHERE id = NEW.from_signal_id
)
BEGIN SELECT RAISE(ABORT, 'signal evolution cannot create a cycle'); END;
