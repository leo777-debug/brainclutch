from __future__ import annotations

import re
from urllib.parse import quote

from .github_common import bounded_integer, get_json, optional_string, required_string

LOGIN = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})")


def run(inputs: dict[str, str], secrets: dict[str, str]) -> dict[str, object]:
    if secrets:
        raise PermissionError("GitHub public profile adapter accepts no secrets")
    username = inputs.get("username", "")
    if not LOGIN.fullmatch(username) or "--" in username or username.endswith("-"):
        raise ValueError("GitHub username is invalid")
    payload = get_json(f"/users/{quote(username, safe='')}")
    login = required_string(payload, "login", maximum=39)
    github_id = payload.get("id")
    if isinstance(github_id, bool) or not isinstance(github_id, int) or github_id < 1:
        raise RuntimeError("GitHub response field 'id' is invalid")
    account_type = required_string(payload, "type", maximum=40)
    display_name = optional_string(payload, "name", maximum=300)
    bio = optional_string(payload, "bio", maximum=1_000)
    company = optional_string(payload, "company", maximum=300)
    location = optional_string(payload, "location", maximum=300)
    created_at = optional_string(payload, "created_at", maximum=64)
    updated_at = optional_string(payload, "updated_at", maximum=64)
    counts = {
        "public_repositories": bounded_integer(payload, "public_repos"),
        "public_gists": bounded_integer(payload, "public_gists"),
        "followers": bounded_integer(payload, "followers"),
        "following": bounded_integer(payload, "following"),
    }
    facts = [f"GitHub public account @{login} ({account_type})."]
    if display_name:
        facts.append(f"Display name: {display_name}.")
    if bio:
        facts.append(f"Public bio: {bio}")
    if company:
        facts.append(f"Public company field: {company}.")
    if location:
        facts.append(f"Public location field: {location}.")
    facts.append(
        f"Public counts: {counts['public_repositories']} repositories, {counts['public_gists']} gists, "
        f"{counts['followers']} followers, following {counts['following']}."
    )
    aliases = [display_name] if display_name and display_name.casefold() != login.casefold() else []
    return {
        "schema": "brainclutch-evidence-v1",
        "items": [{
            "source_type": "github_public_profile",
            "source_uri": f"https://api.github.com/users/{quote(login, safe='')}",
            "external_id": str(github_id),
            "observed_at": updated_at,
            "title": f"GitHub public profile: @{login}",
            "text": "\n".join(facts),
            "metadata": {
                "github_id": github_id,
                "login": login,
                "account_type": account_type,
                "display_name": display_name,
                "bio": bio,
                "company": company,
                "location": location,
                "created_at": created_at,
                "updated_at": updated_at,
                **counts,
            },
            "entities": [
                {"type": "Account", "name": f"github:{login}", "aliases": aliases, "confidence": 1.0},
                {"type": "Service", "name": "GitHub", "aliases": [], "confidence": 1.0},
            ],
            "edges": [{"from": 0, "to": 1, "relationship": "ON_SERVICE", "confidence": 1.0}],
        }],
    }
