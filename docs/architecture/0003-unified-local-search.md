# ADR 0003: Unified local search

Status: accepted — 2026-08-13

## Context

Phase 3 requires one local search surface across observations, episodes,
entities, Signals, and Notes. Results must remain evidence-backed and support
source, date, entity, project, confidence, status, and self-model filters without
introducing a vector database or remote search service.

## Decision

- Use a derived `search_documents` table containing normalized search metadata
  and a content-linked SQLite FTS5 table.
- Maintain the index with SQLite triggers when memory records are inserted or
  updated. Migration 0003 backfills all existing memory.
- Rank full-text results with BM25. Titles carry the strongest weight, followed
  by entity and project terms, then body text.
- Provide a separate literal substring mode for exact phrase searches.
- Treat user queries as data. Full-text input is tokenized and rebuilt into a
  quoted conjunctive FTS expression; it is never accepted as raw FTS syntax.
- Bind every metadata filter as a SQL parameter. Limit result pages to 100 rows
  and offsets to 10,000 rows.
- Preserve `memory_type`, `claim_status`, `owner_scope`, confidence, time,
  connector, source record, and source URI on each result.
- Keep evidence inspection local and read-only. It returns source provenance and
  bounded observation excerpts, never mutation capabilities.
- Keep the existing observation-only FTS index for Phase 1's small deterministic
  reasoner. The unified index serves user and future agent retrieval.

## Consequences

Search remains offline and needs no additional runtime dependency. The derived
index duplicates a small amount of text in SQLite in exchange for one consistent
query path. Entity and project filters currently use normalized terms already
attached to memory; deeper graph-aware expansion belongs to the graph phase.
