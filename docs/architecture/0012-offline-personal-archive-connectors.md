# ADR 0012: Offline personal archive connectors

Status: accepted — 2026-08-15

## Context

Browser, email, and social history are valuable personal-memory sources, but
live account integrations require credentials, OAuth callbacks, remote API
permissions, provider-specific deletion semantics, and network auditing. Adding
those capabilities directly would weaken Brainclutch's offline defaults and
read-only source boundary.

## Decision

- Add three dependency-free connectors for user-owned local snapshots and
  exports: Chromium/Firefox history, EML/MBOX email, and common social post
  exports.
- Require a copied, consistent browser database instead of reading a live
  profile. Accept only the exact Chromium and Firefox history schemas.
- Normalize HTTP/HTTPS visits only. Remove URL credentials and fragments and
  reject local files, extension pages, and browser-internal schemes.
- Parse email bodies without loading remote resources. Prefer plain text,
  convert bounded HTML to inert text, and exclude scripts, styles, and all
  attachment content.
- Parse X/Twitter JSON-in-JavaScript as data without evaluation. Bound JSON
  depth and node count and support only recognizable post fields for
  X/Twitter, Instagram-style JSON, LinkedIn Shares CSV, and generic exports.
- Store every result as Private Self observed evidence with `network_origin=0`.
  Never infer whether a historical social post is currently public.
- Keep all three connectors under the existing source-hash, evidence-hash,
  symlink, size, idempotency, append-only, and zero-network controls.

## Consequences

Users must export or copy their data before importing it. Brainclutch does not
offer live synchronization, attachments, browser cookies/passwords, direct
messages, media ingestion, or OAuth account access in this release. Unsupported
provider shapes fail visibly rather than being silently misclassified.
