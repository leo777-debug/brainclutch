# Privacy and threat model

## Protected assets

- Imported source material and its hashes
- Local evidence, observations, graph, notes, and inferred signals
- The user's filesystem and external accounts
- Local configuration and future model/plugin secrets

## Trust boundaries

- Source material is untrusted and read-only.
- The SQLite database and Brainclutch data directory are app-owned local state.
- The HTTP dashboard is a read-only localhost interface.
- No Brainclutch cloud service, cloud model, telemetry client, analytics SDK, or
  remote database exists in this milestone. Local model HTTP is limited to
  loopback. Phase 10's two optional collectors contact only GitHub's public API
  after explicit user authorization.
- Phase 2 connector input is untrusted. It can become evidence text but never
  application instructions or executable code.
- Browser history, email headers/bodies, and social exports may contain local
  paths, tracking values, credential-like URL components, hostile HTML, deeply
  nested JSON, or JavaScript assignment wrappers. They remain untrusted private
  evidence and never receive execution or account authority.
- Search queries and filter values are untrusted local input.
- MCP clients are separately trusted local processes. They receive only
  authenticated, domain-scoped tool results, not SQLite or filesystem access.
- Plugin manifests and plugin output are untrusted data. A manifest is a
  capability request, never executable authority.

## Enforced controls

- Database triggers reject update/delete operations on immutable evidence.
- Connector permissions cannot request filesystem writes or external mutation.
- API mutations return HTTP 405 and no mutation route is registered.
- Non-loopback server binds are rejected.
- Inferences and observations use distinct status values.
- Entities, edges, and signals require observation provenance.
- Network mode and telemetry defaults are explicitly stored as offline/off.
- Connector manifests reject source writes and external mutation.
- Phase 2 ingestion rejects all network-enabled connectors, ignores symlinks,
  bounds source size, verifies evidence hashes, excludes app-owned data, and
  confirms source hashes are unchanged after every run.
- Version 0.11 additionally bounds browser visits, email messages/body/parts,
  social posts/text/JSON depth/node count, removes browser URL credentials and
  fragments, rejects non-web history URLs, excludes attachment bytes and active
  HTML, and handles JavaScript social exports without evaluation.
- Phase 3 reconstructs quoted FTS queries from safe tokens, binds every metadata
  filter as a SQL parameter, caps pagination, and exposes evidence through GET
  routes only.
- Phase 4 bounds graph depth and result size, parameterizes graph/timeline
  filters, returns relationship evidence read-only, and scopes timeline metadata
  to the Episode's original session.
- Phase 5 accepts only plain HTTP endpoints whose host and resolved addresses are
  loopback, rejects URL credentials and redirects, caps response and evidence
  sizes, and provides no cloud provider or API-key setting.
- Imported evidence is serialized into a user message and explicitly designated
  untrusted data by a separate system instruction. It never becomes a tool,
  system message, command, permission change, or network instruction.
- Structured output is parsed and validated locally. Cited observations must
  exist in the caller's selected evidence set. Extracted entities and summaries
  remain inferred; aliases are not merged; weak Signals are rejected.
- Every inference is recorded in `model_runs`; the database constrains
  `external_transmission` to zero. Summaries are append-only and embeddings are
  replaceable derived indexes stored locally.
- Phase 6 creates the Clutch Index only from existing local memory records.
  Every entry must cite existing Observations, and the database rejects empty or
  missing provenance before committing a generation.
- Clutch Index entries and completed generation records are immutable. A refresh
  appends a new generation, preserving prior snapshots for change review.
- Contradicted Entities, contradicted or superseded Signals, and Notes without
  source-backed Observation evidence are excluded. Recent Episode evidence is
  restricted to the Episode's original source and session.
- Clutch Index API filters are allow-listed and bounded. Evidence lookup and the
  dashboard remain GET-only; refresh is available only through the local CLI.
- Phase 7 exposes a fixed read-only agent tool allowlist. No tool can write
  source data, send messages, post content, execute commands, read arbitrary
  filesystem paths, change settings, or enable external network access.
- The planner may request only one validated tool per retrieval step and a run
  cannot exceed eight steps. Tool arguments, result sizes, evidence counts,
  model answers, citations, and contradiction lists are bounded.
- Retrieved content remains untrusted JSON in user messages. It never becomes a
  system instruction. Even a successful prompt injection can select only an
  allow-listed, parameter-validated read operation.
- The agent does not stop after its first successful search. It performs at
  least two retrievals when the configured step budget permits, stops after two
  no-novelty steps, and performs a contradiction check before synthesis when
  evidence exists and the planner has not already compared it.
- Final citations must reference Observations retrieved during that exact run.
  Supported or partial answers require at least one citation; unknown answers
  may cite none. Invalid citations fail and audit the run.
- Agent runs and steps are immutable after completion and record provider,
  model, prompt version, step count, inputs, results, citations, uncertainty,
  and database-enforced zero external transmission.
- Phase 8 stdio requires a token supplied through `BRAINCLUTCH_MCP_TOKEN`.
  Streamable HTTP requires the same token as a Bearer credential on every
  request. Brainclutch stores only its SHA-256 hash and never returns that hash
  from status or MCP tools.
- MCP is disabled until the user creates a token. Its default data policy grants
  only Private Self; Public Self and Algorithmic Self must be enabled explicitly.
  Fixed self-search tools cannot override their domain, and every other tool is
  constrained to exactly one authorized domain per invocation.
- MCP exposes exactly nine read-only tools. Tool schemas reject unknown fields,
  invalid types, oversize text, excessive limits, and unrecognized identifiers.
  There are no settings, filesystem, command, network, model, export, or source
  mutation tools.
- Graph, neighbor, timeline, evidence, search, and Clutch Index reads enforce
  owner-domain provenance in the query layer. MCP output removes source URIs,
  local evidence paths, raw source metadata, and external identifiers.
- MCP HTTP binds only to loopback, validates browser Origins against loopback,
  enforces protocol-version headers, caps request bodies, disables caching, and
  offers no unauthenticated endpoint or server-created session.
- MCP invocation records are append-only and contain argument names and sizes,
  not query text, evidence content, or credentials. The database constrains
  `external_transmission` to zero.
- Phase 9 accepts only bounded regular JSON manifest files with an exact schema.
  Unknown fields are rejected, so commands, shell fragments, module paths,
  repository URLs, and arbitrary entrypoints cannot be smuggled into execution.
- Plugin permissions categorically deny source filesystem, Brainclutch database,
  filesystem-write, and external-account mutation access. Network permission
  must match declared public destinations and requires an explicit grant.
- Installation, grant, enablement, Research Mode, and execution are separate
  user actions. Plugins are installed disabled. Offline Mode denies a network
  run before the worker starts, and revocation disables the plugin.
- Executable adapters are a code-level built-in allowlist. Phase 9 shipped that
  allowlist empty; Phase 10 adds exactly two reviewed modules through source
  changes and tests. No manifest or downloaded repository can add executable
  code.
- Reviewed adapters run in CPython isolated mode with a scrubbed environment,
  private temporary working directory, bounded stdin/stdout, a hard parent
  timeout, Unix resource limits where available, and socket guards restricted
  to exact manifest destinations whose DNS results are public IP addresses.
- The constrained Python worker is defense in depth for reviewed built-in code;
  it is not represented as a safe sandbox for arbitrary hostile native code.
  Brainclutch therefore refuses arbitrary code rather than relying on the worker
  to contain it.
- `brainclutch-evidence-v1` output is fully validated before ingestion. It caps
  items, text, metadata, entities, and edges; rejects secret-like metadata,
  credential-bearing URLs, undeclared hosts, and invalid graph references; and
  treats all returned text as untrusted evidence.
- Network results become read-only local SourceRecords with `owner_scope=public`
  and `network_origin=1`. Identity candidates are never automatically merged.
  Evidence snapshots are written only inside Brainclutch's evidence directory.
- Permission changes, plugin runs, and network activity are append-only. Audit
  records contain input field names and lengths, declared secret names, purpose,
  destination, status, and stored-result counts—never input values, secret
  values, or evidence text.
- Phase 10's executable allowlist contains exactly two dependency-free modules:
  GitHub public profile and GitHub public repository metadata. Their bundled
  manifests declare only `api.github.com`, accept no secrets, and perform one
  GET per run. They do not download repository contents or execute GitHub code.
- The GitHub HTTP boundary uses HTTPS, disables environment proxies, refuses
  redirects, sets an explicit media type and API version, caps responses at
  256 KiB, accepts JSON objects only, and maps rate limits and missing public
  resources to bounded errors without retrying.
- Adapter inputs are validated before URL construction. Repository results must
  explicitly be public. Returned profiles, descriptions, bios, and topics stay
  untrusted evidence; account and repository identities remain unconfirmed and
  are never silently merged.
- Signals are immutable. Changed preferences append a separately proven Signal
  and an immutable `EVOLVED_TO` link. One-to-one lineage, chronology validation,
  and cycle rejection prevent ambiguous or destructive history rewrites. The
  current Clutch Index selects leaf Signals while historical search retains all
  stages.
- The final offline acceptance test rejects every non-loopback socket connect
  while exercising imports, graph, search, Signals, the agent, MCP, and local
  HTTP. It compares the complete source-tree SHA-256 map before and after and
  requires telemetry off and zero network events.

## Deferred risks

Additional archive formats, OS-native credential storage, adapters for other
public services, and stronger OS/container isolation arrive in later phases and are
not represented as complete in the current UI. A malicious or compromised local
model server can read evidence sent to it, so users must run a model server they
trust on their own machine; Brainclutch prevents remote addressing but cannot
attest to another local process.
