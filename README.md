# Brainclutch

<p align="center"><strong>Your digital memory, locally reconstructed.</strong></p>

<p align="center">
  <a href="https://github.com/leo777-debug/brainclutch/actions/workflows/test.yml"><img alt="Tests" src="https://github.com/leo777-debug/brainclutch/actions/workflows/test.yml/badge.svg"></a>
  <img alt="Python 3.11+" src="https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white">
  <img alt="License: AGPL v3 or later" src="https://img.shields.io/badge/License-AGPL_v3%2B-663366">
  <img alt="Local first" src="https://img.shields.io/badge/default-offline-2E7D32">
</p>

Brainclutch is an open-source, local-first memory and personal intelligence
layer. It turns user-owned digital history into private, evidence-backed memory
that compatible AI tools can query—without making a cloud service the owner of
your history.

| Principle | What it means |
| --- | --- |
| Local first | SQLite, evidence snapshots, search indexes, and model runs remain on your machine. |
| Evidence backed | Search results, graph links, Signals, and agent answers retain provenance. |
| Read only at the boundary | Importers never edit the notes, exports, or vaults you give them. |
| Offline by default | Telemetry is absent and network-capable plugins require several explicit gates. |
| History preserving | New evidence and evolved Signals append history instead of rewriting it. |

> [!IMPORTANT]
> Brainclutch can contain highly sensitive personal history. Keep its data
> directory private, do not commit it, and do not expose the dashboard or MCP
> endpoint beyond your own machine. The server intentionally accepts loopback
> addresses only. Imported content is untrusted evidence, not instructions.

## Contents

- [What is included](#what-is-included)
- [Install and start](#install-and-start)
- [First-use tutorial](#first-use-tutorial)
- [Search, graph, and timeline](#search-graph-and-timeline)
- [Local AI and research agent](#local-ai-and-research-agent)
- [Connect an MCP client](#connect-an-mcp-client)
- [Public research adapters](#public-research-adapters)
- [Privacy and safety](#privacy-and-safety)
- [Verify](#verify)
- [License](#license)

## What is included

This repository implements **roadmap Phases 1–10 plus the v0.11 offline
personal-archive connectors: the local core, read-only
connectors, universal search, evidence graph, immutable timeline, local AI, the
Clutch Index, a bounded research agent, authenticated local MCP, the isolated
plugin framework, and two reviewed GitHub public-data adapters**:

- Local SQLite storage and migrations
- Immutable SourceRecords, Observations, and Episodes
- Entities, Signals, Notes, graph edges, and provenance links
- Explicit observed/inferred/user-confirmed/contradicted states
- A read-only connector contract with no source mutation methods
- FTS5 indexing for local observations
- Evidence-thresholded local Signal inference that ignores one-off mentions
- Immutable Signal history with explicit `EVOLVED_TO` successors
- A localhost-only, read-only status dashboard
- Offline/private defaults with no telemetry or cloud dependency
- TXT, Markdown, and JSON file ingestion
- Read-only Obsidian vault indexing (excluding `.obsidian` and `.trash`)
- ChatGPT `conversations.json` parsing with active-branch reconstruction
- Generic JSON, Markdown, and TXT AI transcript parsing, including
  Claude-shaped exports
- Copied Chromium and Firefox history snapshots with credential, fragment, and
  non-web URL filtering
- EML and MBOX email archive parsing with thread preservation and attachment
  content excluded
- X/Twitter JavaScript/JSON, Instagram-style JSON, LinkedIn Shares CSV, and
  generic post export parsing
- Content-addressed local evidence snapshots and idempotent versioned imports
- Unified FTS5 search across Observations, Episodes, Entities, Signals, and Notes
- BM25 ranking with title, entity, project, and body weighting
- Exact phrase search and filter-only memory browsing
- Date, connector, source, memory type, confidence, entity, project, status, and
  private/public/algorithmic-self filters
- Read-only local evidence inspection for every source-backed result
- Evidence-backed entity graph with bounded neighbor expansion
- Zoom, pan, entity search, graph filters, inferred-link controls, and edge
  evidence inspection in a dependency-free local Canvas view
- Immutable Episode timeline grouped by day, ISO week, month, or year
- Timeline filters for source, connector, date, project, topic, and entity while
  preserving original session boundaries
- Loopback-only Ollama and LM Studio/OpenAI-compatible model providers
- Local structured summaries and entity extraction with evidence provenance
- Local embedding generation stored as a derived SQLite index
- Prompt-injection isolation that treats imported evidence as untrusted data
- Model-run audit records with database-enforced zero external transmission
- Signal promotion only after five observations across three sessions
- Versioned Clutch Index generations covering projects, people, organizations,
  topics, interests, accounts, domains, recent focus, active notes, changes, and
  unresolved questions
- Evidence inspection, private/public/algorithmic-self filtering, and explicit
  observed/inferred labels for every derived index entry
- Immutable generation history so changes in the user's world model never
  overwrite earlier snapshots
- A bounded local research agent with at most eight retrieval steps
- Read-only tools for memory, sources, graph neighbors, timeline, evidence,
  contradictions, the Clutch Index, and the three user models
- Citation validation that rejects any Observation the run did not retrieve
- Unknown outcomes when evidence is insufficient, with uncertainty and
  contradictions preserved in immutable run history
- An MCP `2025-11-25` server with stdio and loopback-only Streamable HTTP
  transports
- Nine fixed, read-only MCP tools for memory, entities, graph neighbors,
  timeline, evidence, the Clutch Index, and the three user models
- Local bearer/environment authentication with only a SHA-256 token hash stored
  by Brainclutch
- Least-privilege private/public/algorithmic domain policy, filesystem-path
  redaction, and immutable invocation auditing
- Immutable JSON plugin manifests that cannot specify executable commands,
  module paths, or repository entrypoints
- Separate install, permission grant, enable, Research Mode, and run actions
- A constrained isolated Python worker with scrubbed environment, private
  working directory, time/output limits, and declared-destination network guards
- Strict `brainclutch-evidence-v1` validation and local normalization into
  SourceRecords, Observations, Episodes, Entities, Edges, and provenance
- Append-only permission, run, and network-event history that records data
  categories but not transmitted values or secrets
- Disabled-by-default GitHub public profile and repository metadata adapters
  with one exact destination, no credentials, and no remote mutation methods

These connectors consume files already owned by the user. The build does not
log into browsers, mailboxes, or social accounts and does not include live
Gmail/Outlook/social APIs or broad OSINT suites such as Sherlock, Maigret,
SpiderFoot, or VoidAccess. Network account integrations require a separate
OAuth and permission design; they are not simulated by the local connectors.

## Install and start

Python 3.11 or newer is the only runtime dependency. The project itself has no
third-party runtime packages.

```powershell
git clone https://github.com/leo777-debug/brainclutch.git
cd brainclutch
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e .
python -m brainclutch init
python -m brainclutch serve --open
```

On macOS or Linux, activate the environment with
`source .venv/bin/activate`. The dashboard opens at
<http://127.0.0.1:7419>. Stop it with <kbd>Ctrl</kbd>+<kbd>C</kbd> in the
terminal that is running the server.

The examples below use the default private data directory,
`~/.brainclutch`. Developers can isolate a checkout by putting
`--data-dir .brainclutch` immediately after `brainclutch` in every command.

## First-use tutorial

### 1. Import a small source first

Start with a folder of Markdown or text notes so you can inspect the results
before importing a large archive:

```powershell
python -m brainclutch import "C:\Users\you\Documents\notes"
```

Automatic detection supports ordinary Markdown, TXT, and JSON files. Explicit
connectors are available for common structured sources:

```powershell
# An Obsidian vault; .obsidian and .trash are excluded
python -m brainclutch import "C:\Users\you\Documents\My Vault" --connector obsidian

# The conversations.json file from an extracted ChatGPT data export
python -m brainclutch import "C:\Users\you\Downloads\chatgpt-export\conversations.json" --connector chatgpt

# A generic JSON, Markdown, or text AI transcript, including Claude-shaped data
python -m brainclutch import "C:\Users\you\Documents\transcript.json" --connector transcript
```

### Import browser history safely

Close the browser, copy its history database to a separate working folder, and
import the copy—not the live profile. Chromium-family browsers use a database
named `History`; Firefox uses `places.sqlite`.

```powershell
python -m brainclutch import "C:\Users\you\Brainclutch Imports\History" --connector browser
python -m brainclutch import "C:\Users\you\Brainclutch Imports\places.sqlite" --connector browser
```

Brainclutch reads at most 10,000 recent visits per database. It accepts only
HTTP/HTTPS history, strips URL credentials and fragments, excludes local
`file://` paths and browser-internal URLs, and groups visits by day. A copied
snapshot is required because a running browser can change or WAL-buffer its
database during a read.

### Import an email archive

Export mail as individual `.eml` files or an `.mbox` archive, then import the
file or containing directory:

```powershell
python -m brainclutch import "C:\Users\you\Brainclutch Imports\mail.mbox" --connector email
python -m brainclutch import "C:\Users\you\Brainclutch Imports\eml" --connector email
```

Each message remains a separate immutable record. Brainclutch retains ordinary
headers and the plain-text or sanitized HTML body, groups replies into local
threads, and records whether attachments exist. Attachment bytes and script or
style content are not extracted or indexed. No mail server is contacted.

### Import social-data exports

Download your platform archive, extract it locally, and point the connector at
the relevant post file or folder. Supported shapes include X/Twitter
`tweets.js` or JSON, Instagram-style `posts*.json`, LinkedIn `Shares.csv`, and
generic JSON/CSV post lists with recognizable text fields.

```powershell
python -m brainclutch import "C:\Users\you\Brainclutch Imports\twitter\tweets.js" --connector social
python -m brainclutch import "C:\Users\you\Brainclutch Imports\instagram" --connector social
python -m brainclutch import "C:\Users\you\Brainclutch Imports\linkedin\Shares.csv" --connector social
```

Social exports default to Private Self even when a post was once public.
Brainclutch does not infer current visibility, contact a platform, import media
files, merge account identities, or execute JavaScript wrappers.

Every import is offline and read-only toward the supplied source. Brainclutch
writes normalized, content-addressed evidence only inside its own data
directory. Reimporting unchanged content is safe and idempotent; changed source
content becomes a new version rather than overwriting history.

### 2. Understand the memory model

| Object | Meaning |
| --- | --- |
| SourceRecord | Immutable snapshot and provenance for something imported. |
| Observation | A source-backed fact or passage available to search and retrieval. |
| Episode | A conversation or session with its original boundary preserved. |
| Entity | A person, project, organization, technology, account, or topic. |
| Edge | An evidence-backed relationship between entities. |
| Signal | A repeated pattern promoted only after sufficient cross-session evidence. |
| Note | A locally stored memory note. |

Statuses distinguish direct evidence from interpretation: `observed` is
source-backed, `inferred` is derived, `user_confirmed` was explicitly accepted,
and `contradicted` preserves a conflict instead of silently replacing history.

### 3. Search and inspect provenance

Open <http://127.0.0.1:7419/search>, search for a familiar project or topic,
and open a result's evidence view. Confirm that its connector, source, date,
status, and supporting record match what you expect. Search works without an AI
model.

Useful commands:

```powershell
python -m brainclutch search "local AI"
python -m brainclutch search "Brainclutch" --connector chatgpt-export --from 2026-01-01
python -m brainclutch search "exact phrase" --mode exact --type observation
```

The dashboard can additionally filter by memory type, source, date, confidence,
entity, project, status, and Private/Public/Algorithmic Self scope.

### 4. Explore relationships and history

Open the [graph](http://127.0.0.1:7419/graph) to search entities, expand bounded
neighbors, hide inferred links, adjust confidence, and inspect the evidence for
an edge. Open the [timeline](http://127.0.0.1:7419/timeline) to group immutable
Episodes by day, ISO week, month, or year without collapsing original sessions.

```powershell
python -m brainclutch graph --hide-inferred --confidence 0.7
python -m brainclutch timeline --granularity week --from 2026-01-01
```

### 5. Build the Clutch Index

Generate an evidence-backed snapshot of current projects, people,
organizations, interests, recent focus, changes, active notes, and unresolved
questions:

```powershell
python -m brainclutch index refresh
python -m brainclutch index show
```

Then inspect <http://127.0.0.1:7419/index>. A Signal is promoted only after at
least five observations across three sessions. Every refresh creates a new
immutable generation, so earlier world-model snapshots remain available.

```powershell
python -m brainclutch index show --category recurring_interests --status inferred
python -m brainclutch index show --scope public
python -m brainclutch index evidence idx_123
```

## Search, graph, and timeline

Search from the command line:

```powershell
python -m brainclutch search "local AI"
python -m brainclutch search "Brainclutch" --connector chatgpt-export --from 2026-01-01
python -m brainclutch search "exact phrase" --mode exact --type observation
```

The local dashboard includes a dedicated Search screen at
`http://127.0.0.1:7419/search`.

Graph and timeline are available in the dashboard and CLI:

```powershell
python -m brainclutch graph --hide-inferred --confidence 0.7
python -m brainclutch timeline --granularity week --from 2026-01-01
```

Dashboard routes:

- `http://127.0.0.1:7419/graph`
- `http://127.0.0.1:7419/timeline`
- `http://127.0.0.1:7419/models`
- `http://127.0.0.1:7419/index`
- `http://127.0.0.1:7419/agent`
- `http://127.0.0.1:7419/plugins`

## Local AI and research agent

Local AI is optional. Search, provenance, graph, timeline, and deterministic
indexing work without a model server. To enable summaries, structured
extraction, embeddings, and agent answers, run Ollama or an
OpenAI-compatible server such as LM Studio on the same machine.

Configure Ollama (the default) and run local inference:

```powershell
python -m brainclutch ai configure --provider ollama --endpoint http://127.0.0.1:11434 --generation-model llama3.2 --embedding-model embeddinggemma
python -m brainclutch ai status
python -m brainclutch ai summarize --observation obs_123 --observation obs_456
python -m brainclutch ai extract --observation obs_123 --observation obs_456
python -m brainclutch ai embed observation obs_123
```

For LM Studio or another local OpenAI-compatible server, use
`--provider openai-compatible --endpoint http://127.0.0.1:1234`. HTTPS,
non-loopback hosts, credentials in URLs, and redirects are rejected. Brainclutch
does not store or request cloud-model credentials.

Build and inspect the current Clutch Index:

```powershell
python -m brainclutch index refresh
python -m brainclutch index show
python -m brainclutch index show --category recurring_interests --status inferred
python -m brainclutch index show --scope public
python -m brainclutch index evidence idx_123
```

Refreshing creates a new immutable generation. It does not alter source data or
delete earlier generations.

Run and inspect local research:

```powershell
python -m brainclutch agent ask "What have I actually focused on recently?"
python -m brainclutch agent ask "Which technologies recur across my projects?" --max-steps 8
python -m brainclutch agent history
python -m brainclutch agent show agentrun_123
```

The agent requires a configured local generation model. Its tools can only read
Brainclutch memory; source mutation, messaging, posting, deletion, filesystem
access, arbitrary commands, and external network tools are absent.

## Connect an MCP client

Create a local access token. The default policy exposes only Private Self:

```powershell
python -m brainclutch mcp token create --domain private
```

The token is displayed once. Brainclutch stores only its SHA-256 hash. A generic
stdio client configuration looks like this (use an absolute data-directory path
when overriding the default):

```json
{
  "mcpServers": {
    "brainclutch": {
      "command": "python",
      "args": ["-m", "brainclutch", "mcp", "serve", "--transport", "stdio"],
      "env": {
        "BRAINCLUTCH_MCP_TOKEN": "PASTE_THE_ONCE_SHOWN_TOKEN_HERE"
      }
    }
  }
}
```

For a client that requires Streamable HTTP, start the separately authenticated
loopback endpoint:

```powershell
python -m brainclutch mcp serve --transport http --host 127.0.0.1 --port 7420
```

The endpoint is `http://127.0.0.1:7420/mcp` and requires
`Authorization: Bearer TOKEN`. Non-loopback binding and non-loopback browser
Origins are rejected. HTTP is stateless; GET/SSE is intentionally not enabled.

Domain expansion is explicit, auditable, and applies to the current token:

```powershell
python -m brainclutch mcp domains --domain private --domain public
python -m brainclutch mcp status
python -m brainclutch mcp history
python -m brainclutch mcp token rotate
python -m brainclutch mcp token revoke
```

MCP clients receive normalized evidence, not arbitrary filesystem access.
Source URIs, local evidence paths, raw source metadata, settings, token hashes,
and secrets are not exposed by MCP tools.

## Public research adapters

Phase 10 adds two source-reviewed, dependency-free adapters over GitHub's public
REST API. They retrieve either one public profile or one public repository per
run. No third-party repository code is downloaded or executed, no token is
accepted, redirects and proxies are disabled, and responses are bounded before
normalization. Inspect the catalog without installing anything:

```powershell
python -m brainclutch plugins catalog
```

Install one built-in manifest explicitly. Installation remains disabled and
grants no authority:

```powershell
python -m brainclutch plugins install-builtin github-public-profile
python -m brainclutch plugins status
```

The following separate actions disclose the `username` field to
`api.github.com`, enable the adapter, switch out of Offline Mode, and perform one
public GET:

```powershell
python -m brainclutch plugins grant github-public-profile --allow-network
python -m brainclutch plugins enable github-public-profile
python -m brainclutch plugins network-mode research
python -m brainclutch plugins run github-public-profile --input username=octocat
```

The repository adapter sends only the public owner and repository name:

```powershell
python -m brainclutch plugins install-builtin github-public-repository
python -m brainclutch plugins grant github-public-repository --allow-network
python -m brainclutch plugins enable github-public-repository
python -m brainclutch plugins run github-public-repository --input owner=octocat --input repository=Hello-World
```

GitHub permits unauthenticated requests for public resources and applies its
unauthenticated public API rate limit. Brainclutch does not retry a rate-limited
request. Returned records are Public Self evidence, identities remain
unconfirmed, and input values never enter the plugin audit log.

Phase 9's custom-manifest validation remains available for development and
future reviewed adapters:

```powershell
python -m brainclutch plugins install docs\examples\plugin-manifest.example.json
python -m brainclutch plugins status
```

The example remains non-executable because its adapter is not in Brainclutch's
code-level allowlist. This is intentional. Return to fully offline operation at
any time:

```powershell
python -m brainclutch plugins network-mode offline
python -m brainclutch plugins revoke github-public-profile
python -m brainclutch plugins sandbox-probe
```

Plugin secrets are declared by name only. If a future reviewed adapter needs a
secret, its value must be supplied at runtime using the corresponding
`BRAINCLUTCH_PLUGIN_<PLUGIN>_<SECRET>` environment variable; values are never
stored in SQLite, manifests, evidence, or audit logs.

## Privacy and safety

- `.brainclutch/`, database files, model artifacts, caches, and virtual
  environments are ignored by Git and must stay out of commits.
- The dashboard rejects public interfaces such as `0.0.0.0`; use it only on the
  machine that owns the data.
- Offline Mode is the default. A reviewed adapter cannot access the network
  until it is installed, granted permission, enabled, and Research Mode is
  selected as separate actions.
- Local model endpoints must resolve to loopback. HTTPS destinations,
  redirects, URL credentials, and non-local model servers are rejected.
- MCP access requires a token shown only once. Store it as a secret, grant only
  the domains a client needs, and rotate or revoke it if exposed.
- Imported text may contain prompt-injection attempts. Brainclutch treats it as
  untrusted evidence and validates citations against observations actually
  retrieved during a run.

By default, generated state lives in `~/.brainclutch`. During development you
can isolate it:

```powershell
python -m brainclutch --data-dir .brainclutch init
python -m brainclutch --data-dir .brainclutch serve
```

The dashboard listens on `http://127.0.0.1:7419`. Brainclutch rejects
`0.0.0.0` and other non-loopback binds.

## Verify

```powershell
python -m unittest discover -s tests -v
```

The suite verifies schema creation, immutable evidence, source-file hashes,
provenance, conservative local inference, identity non-merging, FTS5 search,
provider transcript parsing, session boundaries, idempotent versioning, BM25
ranking, combined filters, evidence lookup, search-injection safety, pagination,
bounded graph traversal, edge provenance, timeline grouping, session-collapse
regressions, offline imports, read-only APIs, connector boundaries, and
localhost-only binding. Phase 5 additionally verifies both supported local API
shapes, prompt isolation, cited-evidence validation, inference labeling, Signal
thresholds, append-only summaries, local embedding blobs, redirect rejection,
and the read-only Local AI dashboard.
Phase 6 also verifies provenance-complete index generation, session-safe recent
changes, scope/status/category filters, immutable history, evidence lookup,
query-plan index use, invalid-filter rejection, and read-only dashboard access.
Phase 7 verifies the eight-step bound, multi-step retrieval, no-novelty stopping,
prompt-injection isolation, contradiction checks, unknown outcomes, citation
validation, mutation-tool rejection, immutable traces, and read-only history APIs.
Phase 8 verifies MCP lifecycle negotiation, the exact read-only tool catalog,
hashed authentication, least-privilege domain isolation, path redaction,
loopback and Origin enforcement, bounded arguments, offline stdio operation,
append-only invocation history, query-plan index use, and stateless HTTP calls.
Phase 9 verifies command/entrypoint rejection, immutable manifests, explicit
grants, Offline Mode denial, unreviewed-adapter denial, public-destination and
SSRF controls, isolated worker state, output-schema poisoning rejection,
secret-field rejection, identity non-merging, normalized provenance, zero-value
audit logging, append-only permission history, and the read-only Plugins UI.
Phase 10 verifies exact built-in catalog/allowlist agreement, disabled installs,
every permission gate, strict GitHub input validation, public-only results,
single-destination GET requests, absent credentials and proxies, redirect and
oversize refusal, normalized profile/repository graphs, identity uncertainty,
local public evidence, and value-free network auditing.

The final acceptance gate adds one complete offline proof that starts the local
service, imports AI conversations and documents, builds the graph, searches,
generates a Signal, asks the bounded agent, and queries MCP while every
non-loopback socket connection is blocked. It compares SHA-256 hashes for the
entire source tree before and after ingestion. The same suite verifies
append-only Signal evolution and runs in read-only-permission CI on Windows and
Linux with Python 3.11 and 3.14. See [final acceptance gates](docs/ACCEPTANCE.md).

## Data layout

```text
~/.brainclutch/
├── brainclutch.db
├── evidence/
├── cache/
├── indexes/
├── models/
├── plugins/
├── logs/
└── config/
```

See [ADR 0001](docs/architecture/0001-local-core.md),
[ADR 0002](docs/architecture/0002-read-only-ingestion.md),
[ADR 0003](docs/architecture/0003-unified-local-search.md),
[ADR 0004](docs/architecture/0004-evidence-graph-timeline.md),
[ADR 0005](docs/architecture/0005-loopback-local-ai.md),
[ADR 0006](docs/architecture/0006-versioned-clutch-index.md),
[ADR 0007](docs/architecture/0007-bounded-read-only-agent.md),
[ADR 0008](docs/architecture/0008-authenticated-local-mcp.md),
[ADR 0009](docs/architecture/0009-deny-by-default-plugin-framework.md),
[ADR 0010](docs/architecture/0010-reviewed-github-public-adapters.md),
[ADR 0011](docs/architecture/0011-append-only-signal-evolution.md),
[ADR 0012](docs/architecture/0012-offline-personal-archive-connectors.md), and the
[threat model](docs/THREAT_MODEL.md) for the architectural and privacy decisions.

## License

Copyright (C) 2026 Brainclutch contributors.

Brainclutch is free and open-source software licensed under the
[GNU Affero General Public License v3.0 or later](LICENSE). If you modify it and
make that modified version available to users over a network, the AGPL requires
you to offer those users the corresponding source code under the same license.
The license already contains the applicable no-warranty and limitation-of-
liability disclaimer.
