# ADR 0011: Append-only Signal evolution

## Status

Accepted for final specification acceptance.

## Context

Preferences and recurring behavior can change. Rewriting an earlier Signal
would erase when and why the prior inference existed, while keeping every old
Signal in the current Clutch Index would misrepresent the user's present world
model. The specification requires both histories and an `EVOLVED_TO`
relationship.

## Decision

Signals become database-enforced immutable records. A changed inference is
inserted as a new Signal with its own evidence, timestamps, confidence, and
method. `signal_evolution` links the predecessor to the successor using the
single allowed relationship `EVOLVED_TO`.

Evolution links are append-only and one-to-one: a Signal can have at most one
predecessor and one successor. The database service validates that both Signals
exist, the successor does not predate its predecessor, and the link cannot form
a cycle. Indexed foreign-key lookups support current-world filtering and
history inspection.

Historical search continues to return both Signals. Clutch Index generation
excludes a Signal with an outgoing evolution link, so the successor represents
the current preference without deleting or modifying the predecessor.

## Consequences

- Every stage remains independently evidence-backed and auditable.
- A correction or changed preference never silently overwrites history.
- Evolution is deliberately a chain rather than an ambiguous merge or branch.
- Existing Signals remain valid after migration; they acquire lineage only
  when an explicit successor is added.
