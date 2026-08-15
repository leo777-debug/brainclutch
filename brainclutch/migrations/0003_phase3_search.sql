CREATE TABLE IF NOT EXISTS search_documents (
    rowid INTEGER PRIMARY KEY,
    memory_type TEXT NOT NULL CHECK (memory_type IN ('observation', 'episode', 'entity', 'signal', 'note')),
    memory_id TEXT NOT NULL,
    source_record_id TEXT,
    connector_id TEXT,
    source_type TEXT,
    source_uri TEXT,
    owner_scope TEXT NOT NULL CHECK (owner_scope IN ('private', 'public', 'algorithmic')),
    occurred_at TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL,
    metadata TEXT NOT NULL DEFAULT '{}',
    entity_terms TEXT NOT NULL DEFAULT '',
    project_terms TEXT NOT NULL DEFAULT '',
    claim_status TEXT NOT NULL CHECK (claim_status IN ('observed', 'inferred', 'user_confirmed', 'contradicted', 'unknown')),
    confidence REAL NOT NULL CHECK (confidence BETWEEN 0 AND 1),
    UNIQUE (memory_type, memory_id)
);

CREATE INDEX IF NOT EXISTS idx_search_documents_filters
ON search_documents(memory_type, connector_id, source_type, owner_scope, occurred_at);

CREATE INDEX IF NOT EXISTS idx_search_documents_source_record
ON search_documents(source_record_id);

CREATE VIRTUAL TABLE IF NOT EXISTS search_documents_fts USING fts5(
    title,
    body,
    entity_terms,
    project_terms,
    content='search_documents',
    content_rowid='rowid',
    tokenize='porter unicode61 remove_diacritics 2'
);

CREATE TRIGGER IF NOT EXISTS search_documents_fts_insert AFTER INSERT ON search_documents BEGIN
    INSERT INTO search_documents_fts(rowid, title, body, entity_terms, project_terms)
    VALUES (new.rowid, new.title, new.body, new.entity_terms, new.project_terms);
END;

CREATE TRIGGER IF NOT EXISTS search_documents_fts_delete AFTER DELETE ON search_documents BEGIN
    INSERT INTO search_documents_fts(search_documents_fts, rowid, title, body, entity_terms, project_terms)
    VALUES ('delete', old.rowid, old.title, old.body, old.entity_terms, old.project_terms);
END;

CREATE TRIGGER IF NOT EXISTS search_documents_fts_update AFTER UPDATE ON search_documents BEGIN
    INSERT INTO search_documents_fts(search_documents_fts, rowid, title, body, entity_terms, project_terms)
    VALUES ('delete', old.rowid, old.title, old.body, old.entity_terms, old.project_terms);
    INSERT INTO search_documents_fts(rowid, title, body, entity_terms, project_terms)
    VALUES (new.rowid, new.title, new.body, new.entity_terms, new.project_terms);
END;

CREATE TRIGGER IF NOT EXISTS search_observation_insert AFTER INSERT ON observations BEGIN
    INSERT OR REPLACE INTO search_documents
    (memory_type, memory_id, source_record_id, connector_id, source_type, source_uri, owner_scope,
     occurred_at, title, body, metadata, entity_terms, project_terms, claim_status, confidence)
    SELECT
        'observation', new.id, new.source_record_id, sr.connector_id, sr.source_type, sr.source_uri,
        sr.owner_scope, COALESCE(new.timestamp, new.created_at), '', new.text, new.structured_metadata,
        new.entity_mentions,
        COALESCE(json_extract(new.structured_metadata, '$.project'), ''),
        new.claim_status, new.importance
    FROM source_records sr WHERE sr.id = new.source_record_id;
END;

CREATE TRIGGER IF NOT EXISTS search_episode_insert AFTER INSERT ON episodes BEGIN
    INSERT OR REPLACE INTO search_documents
    (memory_type, memory_id, source_record_id, connector_id, source_type, source_uri, owner_scope,
     occurred_at, title, body, metadata, entity_terms, project_terms, claim_status, confidence)
    SELECT
        'episode', new.id, new.source_record_id, sr.connector_id, sr.source_type, sr.source_uri,
        sr.owner_scope, COALESCE(new.timestamp, new.created_at), new.title, new.summary, new.metadata,
        COALESCE((SELECT group_concat(entity_mentions, ' ') FROM observations o WHERE o.source_record_id = new.source_record_id), ''),
        COALESCE(json_extract(new.metadata, '$.project'), ''),
        new.claim_status, new.confidence
    FROM source_records sr WHERE sr.id = new.source_record_id;
END;

CREATE TRIGGER IF NOT EXISTS search_entity_insert AFTER INSERT ON entities BEGIN
    INSERT OR REPLACE INTO search_documents
    (memory_type, memory_id, source_record_id, connector_id, source_type, source_uri, owner_scope,
     occurred_at, title, body, metadata, entity_terms, project_terms, claim_status, confidence)
    VALUES (
        'entity', new.id, NULL, NULL, NULL, NULL, 'private', new.created_at,
        new.canonical_name, new.canonical_name || ' ' || new.aliases, new.properties,
        new.canonical_name || ' ' || new.aliases,
        CASE WHEN lower(new.type) = 'project' THEN new.canonical_name ELSE '' END,
        new.claim_status, new.confidence
    );
END;

CREATE TRIGGER IF NOT EXISTS search_entity_update AFTER UPDATE ON entities BEGIN
    UPDATE search_documents SET
        occurred_at = new.updated_at,
        title = new.canonical_name,
        body = new.canonical_name || ' ' || new.aliases,
        metadata = new.properties,
        entity_terms = new.canonical_name || ' ' || new.aliases,
        project_terms = CASE WHEN lower(new.type) = 'project' THEN new.canonical_name ELSE '' END,
        claim_status = new.claim_status,
        confidence = new.confidence
    WHERE memory_type = 'entity' AND memory_id = new.id;
END;

CREATE TRIGGER IF NOT EXISTS search_entity_evidence_insert AFTER INSERT ON entity_evidence BEGIN
    UPDATE search_documents SET
        source_record_id = COALESCE(source_record_id, (
            SELECT o.source_record_id FROM observations o WHERE o.id = new.observation_id
        )),
        connector_id = COALESCE(connector_id, (
            SELECT sr.connector_id FROM observations o JOIN source_records sr ON sr.id = o.source_record_id
            WHERE o.id = new.observation_id
        )),
        source_type = COALESCE(source_type, (
            SELECT sr.source_type FROM observations o JOIN source_records sr ON sr.id = o.source_record_id
            WHERE o.id = new.observation_id
        )),
        source_uri = COALESCE(source_uri, (
            SELECT sr.source_uri FROM observations o JOIN source_records sr ON sr.id = o.source_record_id
            WHERE o.id = new.observation_id
        )),
        owner_scope = COALESCE((
            SELECT sr.owner_scope FROM observations o JOIN source_records sr ON sr.id = o.source_record_id
            WHERE o.id = new.observation_id
        ), owner_scope)
    WHERE memory_type = 'entity' AND memory_id = new.entity_id;
END;

CREATE TRIGGER IF NOT EXISTS search_signal_insert AFTER INSERT ON signals BEGIN
    INSERT OR REPLACE INTO search_documents
    (memory_type, memory_id, source_record_id, connector_id, source_type, source_uri, owner_scope,
     occurred_at, title, body, metadata, entity_terms, project_terms, claim_status, confidence)
    SELECT
        'signal', new.id, sr.id, sr.connector_id, sr.source_type, sr.source_uri, 'algorithmic', new.last_observed,
        new.type, new.statement,
        json_object('evidence_count', new.evidence_count, 'inference_method', new.inference_method,
                    'supporting_observation_ids', json(new.supporting_observation_ids)),
        '', '',
        CASE new.status WHEN 'superseded' THEN 'contradicted' ELSE new.status END,
        new.confidence
    FROM (SELECT 1) seed
    LEFT JOIN source_records sr ON sr.id = (
        SELECT o.source_record_id
        FROM json_each(new.supporting_observation_ids) evidence
        JOIN observations o ON o.id = evidence.value
        LIMIT 1
    );
END;

CREATE TRIGGER IF NOT EXISTS search_note_insert AFTER INSERT ON notes BEGIN
    INSERT OR REPLACE INTO search_documents
    (memory_type, memory_id, source_record_id, connector_id, source_type, source_uri, owner_scope,
     occurred_at, title, body, metadata, entity_terms, project_terms, claim_status, confidence)
    SELECT
        'note', new.id, new.source_record_id, sr.connector_id, sr.source_type, sr.source_uri,
        COALESCE(sr.owner_scope, 'private'), new.updated_at, new.title, new.content,
        json_object('type', new.type, 'state', new.state), '',
        CASE WHEN lower(new.type) = 'project' THEN new.title ELSE '' END,
        'user_confirmed', 1.0
    FROM (SELECT 1) seed LEFT JOIN source_records sr ON sr.id = new.source_record_id;
END;

CREATE TRIGGER IF NOT EXISTS search_note_update AFTER UPDATE ON notes BEGIN
    UPDATE search_documents SET
        occurred_at = new.updated_at,
        title = new.title,
        body = new.content,
        metadata = json_object('type', new.type, 'state', new.state),
        project_terms = CASE WHEN lower(new.type) = 'project' THEN new.title ELSE '' END
    WHERE memory_type = 'note' AND memory_id = new.id;
END;

INSERT OR IGNORE INTO search_documents
(memory_type, memory_id, source_record_id, connector_id, source_type, source_uri, owner_scope,
 occurred_at, title, body, metadata, entity_terms, project_terms, claim_status, confidence)
SELECT 'observation', o.id, o.source_record_id, sr.connector_id, sr.source_type, sr.source_uri,
       sr.owner_scope, COALESCE(o.timestamp, o.created_at), '', o.text, o.structured_metadata,
       o.entity_mentions, COALESCE(json_extract(o.structured_metadata, '$.project'), ''),
       o.claim_status, o.importance
FROM observations o JOIN source_records sr ON sr.id = o.source_record_id;

INSERT OR IGNORE INTO search_documents
(memory_type, memory_id, source_record_id, connector_id, source_type, source_uri, owner_scope,
 occurred_at, title, body, metadata, entity_terms, project_terms, claim_status, confidence)
SELECT 'episode', e.id, e.source_record_id, sr.connector_id, sr.source_type, sr.source_uri,
       sr.owner_scope, COALESCE(e.timestamp, e.created_at), e.title, e.summary, e.metadata,
       COALESCE((SELECT group_concat(entity_mentions, ' ') FROM observations o WHERE o.source_record_id = e.source_record_id), ''),
       COALESCE(json_extract(e.metadata, '$.project'), ''), e.claim_status, e.confidence
FROM episodes e JOIN source_records sr ON sr.id = e.source_record_id;

INSERT OR IGNORE INTO search_documents
(memory_type, memory_id, source_record_id, connector_id, source_type, source_uri, owner_scope,
 occurred_at, title, body, metadata, entity_terms, project_terms, claim_status, confidence)
SELECT 'entity', e.id, sr.id, sr.connector_id, sr.source_type, sr.source_uri,
       COALESCE(sr.owner_scope, 'private'), e.created_at, e.canonical_name,
       e.canonical_name || ' ' || e.aliases, e.properties, e.canonical_name || ' ' || e.aliases,
       CASE WHEN lower(e.type) = 'project' THEN e.canonical_name ELSE '' END,
       e.claim_status, e.confidence
FROM entities e
LEFT JOIN source_records sr ON sr.id = (
    SELECT o.source_record_id
    FROM entity_evidence ee JOIN observations o ON o.id = ee.observation_id
    WHERE ee.entity_id = e.id ORDER BY ee.created_at LIMIT 1
);

INSERT OR IGNORE INTO search_documents
(memory_type, memory_id, source_record_id, connector_id, source_type, source_uri, owner_scope,
 occurred_at, title, body, metadata, entity_terms, project_terms, claim_status, confidence)
SELECT 'signal', s.id, sr.id, sr.connector_id, sr.source_type, sr.source_uri,
       'algorithmic', s.last_observed, s.type, s.statement,
       json_object('evidence_count', s.evidence_count, 'inference_method', s.inference_method,
                   'supporting_observation_ids', json(s.supporting_observation_ids)),
       '', '', CASE s.status WHEN 'superseded' THEN 'contradicted' ELSE s.status END, s.confidence
FROM signals s
LEFT JOIN source_records sr ON sr.id = (
    SELECT o.source_record_id
    FROM json_each(s.supporting_observation_ids) evidence
    JOIN observations o ON o.id = evidence.value
    LIMIT 1
);

INSERT OR IGNORE INTO search_documents
(memory_type, memory_id, source_record_id, connector_id, source_type, source_uri, owner_scope,
 occurred_at, title, body, metadata, entity_terms, project_terms, claim_status, confidence)
SELECT 'note', n.id, n.source_record_id, sr.connector_id, sr.source_type, sr.source_uri,
       COALESCE(sr.owner_scope, 'private'), n.updated_at, n.title, n.content,
       json_object('type', n.type, 'state', n.state), '',
       CASE WHEN lower(n.type) = 'project' THEN n.title ELSE '' END,
       'user_confirmed', 1.0
FROM notes n LEFT JOIN source_records sr ON sr.id = n.source_record_id;

INSERT INTO search_documents_fts(search_documents_fts) VALUES ('rebuild');
