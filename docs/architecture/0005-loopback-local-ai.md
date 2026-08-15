# ADR 0005: Loopback-only local AI

Status: accepted — 2026-08-14

## Context

Phase 5 needs model-independent local summarization, structured extraction, and
embeddings without adding a cloud dependency or weakening evidence provenance.
Imported content is untrusted and may contain prompt-injection instructions.
Model output is also untrusted and cannot become authoritative memory merely
because it is syntactically valid JSON.

## Decision

- Define an asynchronous `LocalModelProvider` interface with `generate`,
  `embed`, and `health_check` methods.
- Implement Ollama's native local chat, tags, and embed endpoints and LM
  Studio-style OpenAI-compatible models, chat-completions, and embeddings.
- Accept only plain HTTP URLs on `localhost`, `127.0.0.1`, or `::1`, verify that
  name resolution remains loopback, reject embedded credentials, and refuse all
  redirects. No remote provider or cloud credential configuration exists.
- Use Python's standard HTTP library and SQLite; Phase 5 adds no runtime
  dependency and no vector database.
- Bound an inference request to 40 Observations and 120,000 evidence characters,
  and bound model responses to 16 MiB.
- Put fixed application instructions in a system message. Serialize selected
  Observations as JSON in a separate user message and explicitly label them as
  untrusted quoted data that cannot change instructions or activate tools.
- Request JSON-schema output, then validate it locally. Every cited Observation
  must exist and belong to the request's selected set.
- Store generated summaries append-only with provider, model, prompt version,
  model-run ID, confidence, inferred status, and supporting Observation IDs.
- Store embeddings as little-endian float32 blobs in SQLite with content hashes.
  Embeddings are derived indexes and may be regenerated for the same memory and
  model.
- Create a new inferred Entity for each extraction result. Do not alias-merge or
  identity-merge model results automatically.
- Promote a model-suggested Signal only with at least five supporting
  Observations across at least three sessions. Return weaker candidates as
  rejected suggestions rather than persistent Signals.
- Audit successes and failures in `model_runs`. The schema fixes
  `external_transmission` at zero. The dashboard exposes status and audit data
  through GET only; mutations remain CLI-local and are not exposed over HTTP.

## Consequences

Brainclutch can use common local inference servers without a provider SDK or
cloud account. Structured generation quality still depends on the selected
model, so schema conformance and provenance checks remain mandatory. A local
model server is a separate trusted process and receives the selected evidence;
the loopback boundary prevents remote endpoints but cannot prove that another
local process is benign.
