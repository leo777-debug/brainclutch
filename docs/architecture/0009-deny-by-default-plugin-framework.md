# ADR 0009: Deny-by-default network plugin framework

## Status

Accepted for Phase 9.

## Context

Brainclutch eventually needs optional public-research adapters, but executing an
arbitrary downloaded repository with the user's filesystem, database, secrets,
and network would violate the product's core privacy model. A declaration that
code is “sandboxed” is not sufficient if the host runtime cannot enforce that
claim against hostile native code.

The framework must also make network transmission understandable before it
happens and normalize all returned information into the same immutable,
evidence-backed memory model as offline connectors.

## Decision

Plugin installation accepts a regular JSON file using the exact
`brainclutch-plugin-v1` schema. The manifest declares an identifier, reviewed
adapter identifier, inputs, network requirement, exact public destination
hostnames, purpose, secret names, output schema, and SPDX license. It must deny:

- source filesystem access;
- direct Brainclutch database access;
- filesystem writes;
- external-account modification.

Unknown manifest fields are rejected. In particular, manifests cannot contain a
command, executable path, Python module, shell fragment, package-install step,
or Git repository entrypoint.

Installing a manifest creates an immutable, disabled local record. Permission
grant, enablement, switching from Offline Mode to Research Mode, and execution
are separate explicit actions. Network grants require `--allow-network`.
Revocation is append-only and disables the plugin.

Executable adapter modules are selected only from a code-level registry in
`plugin_worker.py`. Phase 9 leaves this registry empty. Any later phase must add
each reviewed adapter through a source change and test review; a manifest alone
can never add executable code. Phase 10 subsequently adds the two exact modules
documented in ADR 0010.

Reviewed adapters execute in a constrained child process:

- CPython `-I` isolated mode;
- minimal environment without Brainclutch paths, user variables, or secrets
  beyond explicitly declared runtime values;
- per-run temporary working directory under the app-owned cache;
- bounded request and response sizes;
- parent timeout and process-group termination;
- CPU, address-space, output-file, and process-count limits on supported Unix
  hosts;
- socket resolution/connect guards restricted to exact declared destinations
  and public resolved addresses.

This worker is defense in depth for reviewed Python adapters. It is not treated
as a containment boundary for arbitrary hostile native code. Refusing unknown
code is the primary control. Stronger Windows Job Object, AppContainer,
container, or VM isolation remains future hardening where available.

Adapter output must use `brainclutch-evidence-v1`. Brainclutch validates the
entire bounded output before ingestion, rejects secret-like metadata and
undeclared URLs, stores evidence snapshots locally, and creates SourceRecords,
Observations, Episodes, Entities, Edges, and provenance. Network evidence is
Public Self and identities remain unconfirmed and unmerged.

Permission events, runs, and network events are append-only. Network audit rows
show plugin, destination, purpose, field categories, declared secret names,
status, and result counts. Input values, secret values, and evidence content are
not written to audit logs.

## Consequences

- Phase 9 is safe to ship without enabling any network collector.
- Users can inspect and grant a manifest before an adapter exists or runs.
- Later adapter work has a small, testable contract and cannot bypass local
  provenance storage.
- Native-code containment is intentionally not overclaimed. Unreviewed code is
  refused rather than “sandboxed” with a weak language-level mechanism.
- Network execution is unavailable in Offline Mode even for an enabled and
  granted plugin.
