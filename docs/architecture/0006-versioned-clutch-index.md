# ADR 0006: Versioned, evidence-linked Clutch Index

Status: accepted — 2026-08-14

## Context

Phase 6 needs a compact current world model spanning projects, people,
organizations, topics, recurring interests, accounts, domains, recent focus,
active intentions, changes, and unresolved questions. This view is derived and
must never become a hidden authoritative profile or overwrite historical
memory. Every displayed conclusion must remain traceable to Observations.

## Decision

- Generate the Clutch Index deterministically from existing Entities, Signals,
  Notes, Episodes, and their Observation provenance. Model inference is not
  required to build or browse the index.
- Use a fixed category vocabulary and cap each category at 20 entries. Rank by
  existing confidence, evidence count, recency, and a stable label tie-breaker.
- Include projects only when evidence appears within 180 days and derive recent
  focus from supported projects and topics within 90 days.
- Exclude contradicted Entities, contradicted or superseded Signals, and Notes
  that cannot link to source Observations.
- Treat recurring-interest and recent-focus entries as inferred unless their
  source Signal is explicitly user-confirmed. Preserve observed statuses for
  source-backed Notes and Episodes.
- Restrict a recent-change Episode to Observations from its own SourceRecord and
  session, preventing unrelated conversations in one export from leaking into
  its evidence.
- Create a new `clutch_index_runs` generation for each refresh. Entries reference
  the generation ID, logical source memory type/ID, rank, metadata, confidence,
  status, and supporting Observation IDs.
- Commit an entire generation atomically only after every evidence ID is
  verified. Preserve completed generations and entries with database triggers
  that reject update and delete operations.
- Index `(generation_id, category, rank)` because current-generation category
  reads are the primary dashboard query pattern.
- Expose current snapshots, filters, history, and evidence through bounded
  read-only GET endpoints. Keep refresh on the local CLI; the browser API has no
  mutation method.

## Consequences

The Clutch Index remains simple, local, explainable, and rebuildable without a
vector database or model server. Its fixed heuristics favor conservative output
over speculative completeness. Earlier generations consume additional SQLite
space, but preserve memory evolution and make changes auditable.
