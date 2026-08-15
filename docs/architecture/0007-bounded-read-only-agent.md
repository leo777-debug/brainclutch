# ADR 0007: Bounded, read-only research agent

Status: accepted — 2026-08-14

## Context

Phase 7 must answer questions through iterative local research rather than a
single similarity search. It needs to re-query, inspect sources, follow graph
relationships, compare evidence, check contradictions, cite local Observations,
and admit when an answer is unknown. Imported evidence may contain adversarial
instructions, and the agent must never acquire source-mutation capabilities.

## Decision

- Run planning and answer synthesis through the configured loopback-only local
  model provider. No cloud provider or credential path is added.
- Expose exactly thirteen read-only tools: general/source/entity search, Entity
  and neighbor inspection, timeline and SourceRecord reads, evidence comparison,
  contradiction search, Clutch Index reads, and private/public/algorithmic-self
  search.
- Do not expose connector methods, arbitrary SQL, arbitrary filesystem reads,
  shell commands, settings changes, external network access, or any send,
  update, delete, publish, or post operation.
- Ask the planner for one JSON-schema-constrained tool choice per step. Validate
  the tool name and reconstruct every argument through allowlists and hard
  bounds before execution.
- Limit a run to eight retrieval steps, ten primary results per tool, eighty
  collected Observations, and bounded prompt/result text. Require at least two
  retrieval steps when the budget allows, stop after two steps add no new
  evidence, and add a final contradiction check when needed.
- Keep fixed instructions in system messages and serialize questions, prior
  results, and retrieved evidence as untrusted JSON in separate user messages.
- Generate a structured final answer with supported, partial, or unknown
  outcome, uncertainty, citations, and contradictions. Validate every citation
  against the exact Observation set retrieved during that run. Supported and
  partial answers must cite evidence.
- Record every run and retrieval step locally. Preserve terminal runs and steps
  with database triggers. Store provider, model, prompt version, inputs, results,
  evidence IDs, citations, uncertainty, and an `external_transmission` value
  constrained to zero.
- Keep execution on the local CLI. Expose run history and details through GET
  endpoints only so the browser remains a read-only inspection surface.

## Consequences

The agent can conduct multi-step research over existing Brainclutch services
without introducing a general-purpose tool runtime or source-control powers.
Answer quality depends on the selected local model and indexed evidence, but
unsupported citations fail closed and genuinely missing evidence produces an
explicit unknown result. CLI-only execution is less convenient than a browser
question form, but preserves the current read-only HTTP boundary.
