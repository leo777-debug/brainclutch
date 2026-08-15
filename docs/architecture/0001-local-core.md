# ADR 0001: Local-only Phase 1 core

Status: accepted — 2026-08-13

## Context

Brainclutch must remain useful with the internet disconnected, must not mutate
source material, and must keep every higher-level conclusion traceable to local
evidence. The initial repository contained no application code, dependencies,
or pre-existing architecture.

## Decision

- Use Python 3.11+ and its standard library for the first milestone.
- Use one local SQLite database with FTS5 and relational graph tables.
- Store generated files under one configurable root, `~/.brainclutch` by
  default.
- Bind the dashboard/API to `127.0.0.1`; reject non-loopback hosts.
- Expose only GET endpoints. Source connectors have no mutation interface.
- Enforce SourceRecord, Observation, and Episode immutability with SQLite
  triggers, not UI convention.
- Require Observation provenance for Entity, Edge, and Signal creation.
- Permit only conservative deterministic Signal inference in Phase 1: at least
  five observations across three sessions, with all evidence retained.
- Preserve potentially matching identities as separate entities. Deduplication
  must be an explicit, evidence-backed future operation.
- Keep imported content as untrusted data. It is stored as evidence, never
  interpreted as application instructions.
- Seed telemetry, analytics, crash uploads, and Brainclutch cloud as disabled.

## Consequences

The core runs without package downloads or network access and is easy to audit.
Phase 1 intentionally does not import arbitrary user sources, run a local LLM,
generate embeddings, expose MCP, or execute plugins. Those features remain
separate milestones and must inherit these privacy and provenance constraints.
