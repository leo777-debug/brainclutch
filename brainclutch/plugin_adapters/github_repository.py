from __future__ import annotations

import re
from urllib.parse import quote

from .github_common import bounded_integer, get_json, optional_string, required_string
from .github_profile import LOGIN

REPOSITORY = re.compile(r"[A-Za-z0-9_.-]{1,100}")


def run(inputs: dict[str, str], secrets: dict[str, str]) -> dict[str, object]:
    if secrets:
        raise PermissionError("GitHub public repository adapter accepts no secrets")
    owner = inputs.get("owner", "")
    repository = inputs.get("repository", "")
    if not LOGIN.fullmatch(owner) or "--" in owner or owner.endswith("-"):
        raise ValueError("GitHub repository owner is invalid")
    if not REPOSITORY.fullmatch(repository) or repository in {".", ".."}:
        raise ValueError("GitHub repository name is invalid")
    payload = get_json(f"/repos/{quote(owner, safe='')}/{quote(repository, safe='')}")
    full_name = required_string(payload, "full_name", maximum=240)
    name = required_string(payload, "name", maximum=100)
    github_id = payload.get("id")
    if isinstance(github_id, bool) or not isinstance(github_id, int) or github_id < 1:
        raise RuntimeError("GitHub response field 'id' is invalid")
    owner_payload = payload.get("owner")
    if not isinstance(owner_payload, dict):
        raise RuntimeError("GitHub response field 'owner' is invalid")
    owner_login = required_string(owner_payload, "login", maximum=39)
    if payload.get("private") is not False or payload.get("visibility", "public") != "public":
        raise PermissionError("GitHub adapter accepts only public repositories")
    description = optional_string(payload, "description", maximum=2_000)
    language = optional_string(payload, "language", maximum=100)
    default_branch = optional_string(payload, "default_branch", maximum=255)
    created_at = optional_string(payload, "created_at", maximum=64)
    updated_at = optional_string(payload, "updated_at", maximum=64)
    pushed_at = optional_string(payload, "pushed_at", maximum=64)
    topics = payload.get("topics", [])
    if not isinstance(topics, list) or len(topics) > 100 or any(not isinstance(topic, str) or len(topic) > 100 for topic in topics):
        raise RuntimeError("GitHub response field 'topics' is invalid")
    license_payload = payload.get("license")
    license_spdx = None
    if license_payload is not None:
        if not isinstance(license_payload, dict):
            raise RuntimeError("GitHub response field 'license' is invalid")
        license_spdx = optional_string(license_payload, "spdx_id", maximum=100)
    counts = {
        "stars": bounded_integer(payload, "stargazers_count"),
        "forks": bounded_integer(payload, "forks_count"),
        "open_issues": bounded_integer(payload, "open_issues_count"),
        "watchers": bounded_integer(payload, "subscribers_count"),
    }
    facts = [f"GitHub public repository {full_name}."]
    if description:
        facts.append(f"Description: {description}")
    if language:
        facts.append(f"Primary language: {language}.")
    if topics:
        facts.append(f"Topics: {', '.join(topics)}.")
    facts.append(
        f"Public counts: {counts['stars']} stars, {counts['forks']} forks, "
        f"{counts['open_issues']} open issues, {counts['watchers']} subscribers."
    )
    return {
        "schema": "brainclutch-evidence-v1",
        "items": [{
            "source_type": "github_public_repository",
            "source_uri": f"https://api.github.com/repos/{quote(owner_login, safe='')}/{quote(name, safe='')}",
            "external_id": str(github_id),
            "observed_at": updated_at,
            "title": f"GitHub public repository: {full_name}",
            "text": "\n".join(facts),
            "metadata": {
                "github_id": github_id,
                "full_name": full_name,
                "owner_login": owner_login,
                "description": description,
                "language": language,
                "topics": topics,
                "license_spdx": license_spdx,
                "default_branch": default_branch,
                "fork": payload.get("fork") is True,
                "archived": payload.get("archived") is True,
                "created_at": created_at,
                "updated_at": updated_at,
                "pushed_at": pushed_at,
                **counts,
            },
            "entities": [
                {"type": "Repository", "name": f"github:{full_name}", "aliases": [], "confidence": 1.0},
                {"type": "Account", "name": f"github:{owner_login}", "aliases": [], "confidence": 1.0},
                {"type": "Service", "name": "GitHub", "aliases": [], "confidence": 1.0},
            ],
            "edges": [
                {"from": 0, "to": 1, "relationship": "OWNED_BY", "confidence": 1.0},
                {"from": 0, "to": 2, "relationship": "HOSTED_ON", "confidence": 1.0},
            ],
        }],
    }
