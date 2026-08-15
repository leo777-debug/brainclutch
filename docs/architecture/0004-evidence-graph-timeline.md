# ADR 0004: Evidence graph and immutable timeline

Status: accepted — 2026-08-14

## Context

Phase 4 needs two views over the same local evidence: a navigable relationship
graph and a chronological Episode history. Neither view may invent provenance,
merge unrelated sessions, require Neo4j, or load a network-hosted visualization
library.

## Decision

- Keep entities, edges, and edge evidence in SQLite relational tables.
- Bound graph responses to 100 nodes and neighbor expansion to two hops.
- Apply entity, connector, evidence-date, and confidence filters in SQL.
- Treat inferred, observed, and user-confirmed links as distinct states. The API
  supports hiding inferred links and a user-confirmed-only mode.
- Return evidence counts on every edge and expose a separate read-only endpoint
  containing the supporting Observations and SourceRecords.
- Project imported records conservatively into the graph: each source becomes an
  observed Document/Conversation node; explicit connector mentions become
  separate unresolved Mention nodes. Mentions are never identity-merged.
- Render the graph with a small local HTML Canvas force layout. This preserves
  offline installation and avoids shipping a remote runtime dependency. The UI
  supports zoom, pan, entity search, filters, node selection, neighbor expansion,
  collapse, and edge-evidence inspection.
- Build the timeline from immutable Episodes and group them in Python by day,
  ISO week, month, or year.
- Filter Episode topics, projects, and entities only against Observations in the
  same source and session. Observations from another conversation in the same
  export file cannot affect the Episode.
- Page timeline reads and preserve each Episode's `session_id` in responses and
  the UI.

## Consequences

The graph is dependency-free and local, though the force layout is intentionally
lighter than a specialist graph package. Graph meaning remains limited by
evidence-backed entities and edges currently stored in Brainclutch. Timeline
grouping changes navigation only; historical Episodes stay append-only and
separate.
