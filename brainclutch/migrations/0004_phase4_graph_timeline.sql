CREATE INDEX IF NOT EXISTS idx_edges_status_confidence_created
ON edges(claim_status, confidence, created_at);

CREATE INDEX IF NOT EXISTS idx_edges_relationship
ON edges(relationship);

CREATE INDEX IF NOT EXISTS idx_edge_evidence_observation
ON edge_evidence(observation_id, edge_id);

CREATE INDEX IF NOT EXISTS idx_entity_evidence_observation
ON entity_evidence(observation_id, entity_id);

CREATE INDEX IF NOT EXISTS idx_episodes_source_timestamp
ON episodes(source_record_id, timestamp);

CREATE INDEX IF NOT EXISTS idx_observations_session_timestamp
ON observations(session_id, timestamp);

CREATE TRIGGER IF NOT EXISTS phase4_episode_source_entity_insert AFTER INSERT ON episodes BEGIN
    INSERT OR IGNORE INTO entities
    (id, type, canonical_name, aliases, properties, confidence, claim_status, created_at, updated_at)
    SELECT
        'ent_source_' || substr(new.source_record_id, 5),
        CASE sr.source_type
            WHEN 'ai_conversation' THEN 'Conversation'
            WHEN 'obsidian_note' THEN 'Document'
            WHEN 'document' THEN 'Document'
            ELSE 'Source'
        END,
        new.title, '[]', json_object('source_record_id', new.source_record_id, 'projection', 'observed_source_v1'),
        1.0, 'observed', new.created_at, new.created_at
    FROM source_records sr WHERE sr.id = new.source_record_id;

    INSERT OR IGNORE INTO entity_evidence(entity_id, observation_id, created_at)
    SELECT 'ent_source_' || substr(new.source_record_id, 5), o.id, new.created_at
    FROM observations o WHERE o.source_record_id = new.source_record_id;

    INSERT OR IGNORE INTO entities
    (id, type, canonical_name, aliases, properties, confidence, claim_status, created_at, updated_at)
    SELECT
        'ent_mention_' || substr(o.id, 5) || '_' || mention.key,
        'Mention', CAST(mention.value AS TEXT), '[]',
        json_object('identity_status', 'unresolved', 'projection', 'explicit_mention_v1'),
        1.0, 'observed', o.created_at, o.created_at
    FROM observations o, json_each(o.entity_mentions) mention
    WHERE o.source_record_id = new.source_record_id AND trim(CAST(mention.value AS TEXT)) <> '';

    INSERT OR IGNORE INTO entity_evidence(entity_id, observation_id, created_at)
    SELECT 'ent_mention_' || substr(o.id, 5) || '_' || mention.key, o.id, o.created_at
    FROM observations o, json_each(o.entity_mentions) mention
    WHERE o.source_record_id = new.source_record_id AND trim(CAST(mention.value AS TEXT)) <> '';

    INSERT OR IGNORE INTO edges
    (id, from_entity_id, relationship, to_entity_id, confidence, claim_status, properties, created_at)
    SELECT
        'edge_mention_' || substr(o.id, 5) || '_' || mention.key,
        'ent_source_' || substr(new.source_record_id, 5), 'MENTIONS',
        'ent_mention_' || substr(o.id, 5) || '_' || mention.key,
        1.0, 'observed', json_object('projection', 'explicit_mention_v1'), o.created_at
    FROM observations o, json_each(o.entity_mentions) mention
    WHERE o.source_record_id = new.source_record_id AND trim(CAST(mention.value AS TEXT)) <> '';

    INSERT OR IGNORE INTO edge_evidence(edge_id, observation_id, created_at)
    SELECT 'edge_mention_' || substr(o.id, 5) || '_' || mention.key, o.id, o.created_at
    FROM observations o, json_each(o.entity_mentions) mention
    WHERE o.source_record_id = new.source_record_id AND trim(CAST(mention.value AS TEXT)) <> '';
END;

CREATE TRIGGER IF NOT EXISTS phase4_observation_graph_insert AFTER INSERT ON observations
WHEN EXISTS (SELECT 1 FROM entities WHERE id = 'ent_source_' || substr(new.source_record_id, 5))
BEGIN
    INSERT OR IGNORE INTO entity_evidence(entity_id, observation_id, created_at)
    VALUES ('ent_source_' || substr(new.source_record_id, 5), new.id, new.created_at);

    INSERT OR IGNORE INTO entities
    (id, type, canonical_name, aliases, properties, confidence, claim_status, created_at, updated_at)
    SELECT 'ent_mention_' || substr(new.id, 5) || '_' || mention.key,
           'Mention', CAST(mention.value AS TEXT), '[]',
           json_object('identity_status', 'unresolved', 'projection', 'explicit_mention_v1'),
           1.0, 'observed', new.created_at, new.created_at
    FROM json_each(new.entity_mentions) mention WHERE trim(CAST(mention.value AS TEXT)) <> '';

    INSERT OR IGNORE INTO entity_evidence(entity_id, observation_id, created_at)
    SELECT 'ent_mention_' || substr(new.id, 5) || '_' || mention.key, new.id, new.created_at
    FROM json_each(new.entity_mentions) mention WHERE trim(CAST(mention.value AS TEXT)) <> '';

    INSERT OR IGNORE INTO edges
    (id, from_entity_id, relationship, to_entity_id, confidence, claim_status, properties, created_at)
    SELECT 'edge_mention_' || substr(new.id, 5) || '_' || mention.key,
           'ent_source_' || substr(new.source_record_id, 5), 'MENTIONS',
           'ent_mention_' || substr(new.id, 5) || '_' || mention.key,
           1.0, 'observed', json_object('projection', 'explicit_mention_v1'), new.created_at
    FROM json_each(new.entity_mentions) mention WHERE trim(CAST(mention.value AS TEXT)) <> '';

    INSERT OR IGNORE INTO edge_evidence(edge_id, observation_id, created_at)
    SELECT 'edge_mention_' || substr(new.id, 5) || '_' || mention.key, new.id, new.created_at
    FROM json_each(new.entity_mentions) mention WHERE trim(CAST(mention.value AS TEXT)) <> '';
END;

INSERT OR IGNORE INTO entities
(id, type, canonical_name, aliases, properties, confidence, claim_status, created_at, updated_at)
SELECT
    'ent_source_' || substr(ep.source_record_id, 5),
    CASE sr.source_type
        WHEN 'ai_conversation' THEN 'Conversation'
        WHEN 'obsidian_note' THEN 'Document'
        WHEN 'document' THEN 'Document'
        ELSE 'Source'
    END,
    ep.title, '[]', json_object('source_record_id', ep.source_record_id, 'projection', 'observed_source_v1'),
    1.0, 'observed', ep.created_at, ep.created_at
FROM episodes ep JOIN source_records sr ON sr.id = ep.source_record_id;

INSERT OR IGNORE INTO entity_evidence(entity_id, observation_id, created_at)
SELECT 'ent_source_' || substr(o.source_record_id, 5), o.id, o.created_at
FROM observations o
WHERE EXISTS (SELECT 1 FROM episodes ep WHERE ep.source_record_id = o.source_record_id);

INSERT OR IGNORE INTO entities
(id, type, canonical_name, aliases, properties, confidence, claim_status, created_at, updated_at)
SELECT 'ent_mention_' || substr(o.id, 5) || '_' || mention.key,
       'Mention', CAST(mention.value AS TEXT), '[]',
       json_object('identity_status', 'unresolved', 'projection', 'explicit_mention_v1'),
       1.0, 'observed', o.created_at, o.created_at
FROM observations o, json_each(o.entity_mentions) mention
WHERE trim(CAST(mention.value AS TEXT)) <> ''
  AND EXISTS (SELECT 1 FROM episodes ep WHERE ep.source_record_id = o.source_record_id);

INSERT OR IGNORE INTO entity_evidence(entity_id, observation_id, created_at)
SELECT 'ent_mention_' || substr(o.id, 5) || '_' || mention.key, o.id, o.created_at
FROM observations o, json_each(o.entity_mentions) mention
WHERE trim(CAST(mention.value AS TEXT)) <> ''
  AND EXISTS (SELECT 1 FROM episodes ep WHERE ep.source_record_id = o.source_record_id);

INSERT OR IGNORE INTO edges
(id, from_entity_id, relationship, to_entity_id, confidence, claim_status, properties, created_at)
SELECT 'edge_mention_' || substr(o.id, 5) || '_' || mention.key,
       'ent_source_' || substr(o.source_record_id, 5), 'MENTIONS',
       'ent_mention_' || substr(o.id, 5) || '_' || mention.key,
       1.0, 'observed', json_object('projection', 'explicit_mention_v1'), o.created_at
FROM observations o, json_each(o.entity_mentions) mention
WHERE trim(CAST(mention.value AS TEXT)) <> ''
  AND EXISTS (SELECT 1 FROM episodes ep WHERE ep.source_record_id = o.source_record_id);

INSERT OR IGNORE INTO edge_evidence(edge_id, observation_id, created_at)
SELECT 'edge_mention_' || substr(o.id, 5) || '_' || mention.key, o.id, o.created_at
FROM observations o, json_each(o.entity_mentions) mention
WHERE trim(CAST(mention.value AS TEXT)) <> ''
  AND EXISTS (SELECT 1 FROM episodes ep WHERE ep.source_record_id = o.source_record_id);
