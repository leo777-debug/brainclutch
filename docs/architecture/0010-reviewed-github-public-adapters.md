# ADR 0010: Reviewed GitHub public metadata adapters

## Status

Accepted for Phase 10.

## Context

The Phase 9 framework is deny-by-default but deliberately has no executable
adapter. Phase 10 needs one or two useful public-research integrations that can
prove the complete permission, sandbox, normalization, provenance, and audit
path without importing a large OSINT repository or overclaiming isolation.

A generic URL fetcher would undermine exact-destination policy and invite SSRF.
Executing Sherlock, Maigret, SpiderFoot, VoidAccess, or an arbitrary downloaded
repository would introduce much broader dependencies, licenses, subprocesses,
and containment requirements than this first adapter phase should accept.

## Decision

Brainclutch includes exactly two source-reviewed built-in adapters:

- `github-public-profile-v1` performs `GET /users/{username}`;
- `github-public-repository-v1` performs `GET /repos/{owner}/{repository}`.

Both use GitHub's documented public REST API at the sole declared destination
`api.github.com`. They are dependency-free and unauthenticated. They accept no
token or other secret, download no repository contents, execute no remote code,
and expose no external mutation operation.

The shared client:

- constructs paths only from bounded GitHub identifiers;
- uses HTTPS and a GET-only request;
- sends GitHub's JSON media type, an explicit API version, and a Brainclutch
  User-Agent;
- disables environment proxies and refuses every redirect;
- reads at most 256 KiB and accepts only JSON objects;
- does not retry missing, denied, or rate-limited requests.

The profile adapter keeps public profile fields and creates an unconfirmed
Account linked to the GitHub Service. The repository adapter rejects private
responses, keeps bounded public metadata, and creates an unconfirmed Repository
linked to its owner Account and GitHub Service. Remote bios, descriptions, and
topics remain untrusted observed evidence.

Bundled manifests appear in a read-only catalog but are not automatically
installed. `install-builtin` writes the same immutable, disabled manifest used
by the Phase 9 framework. Grant with `--allow-network`, enablement, and Research
Mode remain separate explicit gates. Offline Mode remains the default.

No GitHub source code is copied. The adapter implementation is part of
Brainclutch and distributed under `AGPL-3.0-or-later`; the manifest license
field describes that adapter code, not ownership of retrieved public data.

## Consequences

- Phase 10 exercises a real reviewed network path without weakening the Phase 9
  trust boundary.
- A user can inspect the exact fields and destination before installation or
  permission grant.
- Unauthenticated GitHub public API rate limits apply. Brainclutch surfaces the
  failure and does not automatically retry.
- Broader OSINT tools remain deferred until their dependency, license, output,
  and stronger containment requirements are reviewed independently.
