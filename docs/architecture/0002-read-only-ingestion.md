# ADR 0002: Read-only local ingestion

Status: accepted — 2026-08-13

## Context

Phase 2 adds local files, Obsidian notes, ChatGPT exports, and other AI
transcripts. Version 0.11 extends the same boundary to copied browser history,
email archives, and social-data exports. Connectors must not mutate sources, access the network, collapse
separate conversation sessions, or create unsupported inferred entities.

## Decision

- All built-in Phase 2 connectors implement the same read-only contract and
  ship a human-readable permission manifest.
- The ingestion service rejects connectors that declare network access.
- Files are read as regular files only. Symlinks are ignored/rejected and each
  file is limited to 32 MiB in this phase.
- Source hashes are checked before and after every run. Brainclutch-generated
  data directories are excluded when nested below an imported directory.
- A content-addressed evidence snapshot is stored under
  `~/.brainclutch/evidence/<connector>/`. The snapshot hash is verified before
  it is accepted.
- SourceRecord, Observation, and Episode rows are written in one SQLite
  transaction. Reimporting an unchanged source is idempotent; changed content
  becomes a new immutable version.
- Each AI conversation receives its own stable session id. ChatGPT's active
  branch is reconstructed from `current_node`; unrelated and abandoned branches
  are not merged into the conversation episode.
- Generic JSON, Markdown, and TXT transcript formats are normalized without
  assuming provider-specific meaning. Claude-shaped exports are supported by
  this generic adapter.
- Chromium `History` and Firefox `places.sqlite` must be closed, copied
  snapshots. Only bounded HTTP/HTTPS visits are normalized; credentials,
  fragments, non-web schemes, and browser-internal URLs are excluded.
- EML and MBOX messages retain headers, bounded body text, timestamps, and
  local thread IDs. Attachment content, HTML scripts, and styles are excluded.
- X/Twitter, Instagram-style, LinkedIn Shares, and generic social post exports
  are parsed as private observed evidence. JavaScript wrappers are treated only
  as data containers and are never executed.
- Connector content is recorded as untrusted observed evidence. Automated topic,
  project, and identity inference remains outside this parsing phase.

## Consequences

Phase 2 imports work without the internet or third-party packages. Evidence
snapshots use additional local disk space. Large archives and provider formats
outside the supported shapes fail visibly rather than being guessed at.
