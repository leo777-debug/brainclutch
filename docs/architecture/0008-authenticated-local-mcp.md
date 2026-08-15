# ADR 0008: Authenticated local read-only MCP

## Status

Accepted for Phase 8.

## Context

Brainclutch needs to expose local memory and its evidence graph to compatible AI
clients without granting direct SQLite, filesystem, settings, model, or source
access. The MCP boundary handles highly personal data, so being on the same
machine is not sufficient authorization. The server also has to preserve the
Private Self, Public Self, and Algorithmic Self boundaries.

MCP defines stdio and Streamable HTTP transports. Stdio is the broadest local
client compatibility path and does not create a listening socket. Some clients
require an HTTP endpoint, which adds DNS-rebinding and unauthenticated-localhost
risks.

## Decision

Brainclutch implements MCP revision `2025-11-25` directly over JSON-RPC 2.0,
while negotiating the earlier `2025-06-18`, `2025-03-26`, and `2024-11-05`
revisions for compatible tool-only clients. The implementation has no new
runtime dependency.

Two transports are supported:

- Newline-delimited stdio, authenticated by the
  `BRAINCLUTCH_MCP_TOKEN` environment variable.
- Stateless Streamable HTTP JSON responses at `/mcp`, bound to loopback only and
  authenticated with a Bearer token on every request. GET/SSE is not enabled.

The user explicitly creates or rotates a 256-bit random token. Only its SHA-256
hash is stored in SQLite. MCP remains disabled before token creation and after
revocation. The initial domain grant is `private`; expanding it is a separate
CLI action.

The MCP tool catalog is fixed to:

1. `brainclutch.search`
2. `brainclutch.get_entity`
3. `brainclutch.get_neighbors`
4. `brainclutch.timeline`
5. `brainclutch.get_evidence`
6. `brainclutch.get_clutch_index`
7. `brainclutch.search_private_self`
8. `brainclutch.search_public_self`
9. `brainclutch.search_algorithmic_self`

Every tool is annotated read-only, idempotent, non-destructive, and closed-world.
Inputs are allow-listed and bounded. Each invocation resolves to exactly one
authorized owner domain. Graph and timeline services enforce owner-domain
provenance at the SQL query layer.

Results omit source URIs, local evidence paths, raw source metadata, and external
identifiers. They contain normalized memory records and stable Brainclutch IDs,
which allow evidence citation without granting arbitrary filesystem access.

Every tool call appends an immutable `mcp_invocations` record. Audit rows record
the tool, transport, client label, protocol revision, domain, status, result
count, and argument names/sizes. They never contain the authentication token,
query text, or returned evidence.

## Consequences

- Desktop clients can query Brainclutch without a cloud backend or local model.
- A stolen token grants access only to its configured domains until rotated or
  revoked; it does not grant source mutation or filesystem capabilities.
- Users must copy the once-shown token into their MCP client configuration.
- Raw-source paths are deliberately unavailable over MCP; clients cite stable
  local record IDs instead.
- HTTP has no server sessions, streaming, prompts, resources, sampling, or
  elicitation. These capabilities can be added only with a demonstrated need
  and a new security review.
- OS-native credential storage remains future hardening. Brainclutch itself does
  not persist the raw token.
