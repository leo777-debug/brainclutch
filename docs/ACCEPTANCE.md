# Final acceptance gates

Brainclutch's roadmap ends at Phase 10. This document maps specification
sections 59–62 to executable tests and records the final local-first release
gate. The complete suite runs in `.github/workflows/test.yml` on Windows and
Linux with both the minimum supported Python and the current development
version.

## End-to-end offline proof

`tests/test_acceptance_offline.py` performs the required workflow under a
socket guard that rejects every non-loopback connection:

1. starts the localhost Brainclutch HTTP service;
2. imports three ChatGPT conversations;
3. imports Markdown and text documents;
4. builds and queries the evidence graph;
5. runs unified FTS search;
6. generates a thresholded, provenance-backed Signal;
7. asks the bounded agent using an in-process local-provider fixture;
8. negotiates and queries the authenticated MCP stdio server;
9. queries the local HTTP search API.

The test records every prohibited connection attempt and requires the list to
remain empty. It also requires Offline Mode, telemetry off, and zero plugin
network events.

## Source immutability gate

The acceptance fixture hashes every source file before ingestion and compares
the complete relative-path-to-SHA-256 map afterward. Any rename, addition,
deletion, or byte change fails the test and therefore fails CI. Focused
connector tests repeat the same invariant for local files, Obsidian, ChatGPT,
Claude-shaped transcripts, and Markdown transcripts.

## Network audit gate

Focused Phase 9 and 10 tests prove that Offline Mode denies a network plugin
before its worker starts. A permitted simulated public run must record:

- plugin identifier;
- exact destination;
- timestamp;
- declared purpose;
- input category;
- result count and outcome.

Audit records may contain field and secret names but never input values, secret
values, or returned evidence content.

## Section 59 coverage map

| Requirement | Primary automated coverage |
| --- | --- |
| Source files and directory hashes unchanged | `test_acceptance_offline.py`, `test_phase2_connectors.py` |
| Connector read-only enforcement and no write methods | `test_connector_contract.py` |
| Localhost-only APIs | `test_core.py`, `test_phase8_mcp.py` |
| Offline Mode has zero outbound requests | `test_acceptance_offline.py` |
| Network plugins require explicit permission | `test_phase9_plugins.py`, `test_phase10_adapters.py` |
| Session boundaries | `test_phase2_connectors.py`, `test_phase4_graph_timeline.py` |
| Provenance integrity | `test_core.py`, Phases 3–10 focused suites |
| Entity deduplication and false identity merging | idempotent ingestion in `test_phase2_connectors.py`; uncertainty/non-merging in `test_core.py` and `test_phase9_plugins.py` |
| Signal overgeneration | `test_core.py`, `test_phase5_local_ai.py` |
| Signal evolution | `test_core.py` append-only `EVOLVED_TO` lineage test |
| FTS search | `test_phase3_search.py` |
| Graph traversal | `test_phase4_graph_timeline.py` |
| Agent iteration | `test_phase7_agent.py` |
| MCP read-only enforcement | `test_phase8_mcp.py` |
| Prompt-injection isolation | `test_phase5_local_ai.py`, `test_phase7_agent.py` |
| Plugin permission enforcement | `test_phase9_plugins.py`, `test_phase10_adapters.py` |
| Telemetry disabled | `test_core.py`, `test_acceptance_offline.py` |

## Signal history

Signals are immutable. A changed preference becomes a new evidence-backed
Signal linked from its predecessor through an append-only `EVOLVED_TO` row.
The current Clutch Index omits Signals that have successors, while historical
search retains both statements. The database rejects branching predecessors,
multiple parents, reversed chronology, cycles, updates, and deletions.
