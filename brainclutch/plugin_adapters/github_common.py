from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any

API_ROOT = "https://api.github.com"
MAX_RESPONSE_BYTES = 262_144
REQUEST_TIMEOUT_SECONDS = 10.0


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> None:
        return None


def get_json(path: str) -> dict[str, Any]:
    if not path.startswith("/") or "?" in path or "#" in path or "\\" in path:
        raise ValueError("GitHub adapter path is invalid")
    request = urllib.request.Request(
        f"{API_ROOT}{path}",
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "Brainclutch/0.10 (local public-research adapter)",
            "X-GitHub-Api-Version": "2022-11-28",
        },
        method="GET",
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    try:
        with opener.open(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            if response.status != 200:
                raise RuntimeError(f"GitHub returned HTTP {response.status}")
            content_type = response.headers.get_content_type()
            if content_type != "application/json":
                raise RuntimeError("GitHub returned a non-JSON response")
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as exc:
        status = exc.code
        exc.close()
        if 300 <= status < 400:
            raise RuntimeError("GitHub redirect was refused") from exc
        if status == 404:
            raise LookupError("GitHub public resource was not found") from exc
        if status in {403, 429}:
            raise RuntimeError("GitHub public API rate limit or access policy blocked the request") from exc
        raise RuntimeError(f"GitHub returned HTTP {status}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError("GitHub public API request failed") from exc
    if len(raw) > MAX_RESPONSE_BYTES:
        raise RuntimeError("GitHub response exceeds the adapter limit")
    try:
        payload = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError("GitHub returned invalid JSON") from exc
    if not isinstance(payload, dict):
        raise RuntimeError("GitHub response must be an object")
    return payload


def required_string(payload: dict[str, Any], field: str, *, maximum: int = 500) -> str:
    value = payload.get(field)
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise RuntimeError(f"GitHub response field '{field}' is invalid")
    return value.strip()


def optional_string(payload: dict[str, Any], field: str, *, maximum: int = 2_000) -> str | None:
    value = payload.get(field)
    if value is None:
        return None
    if not isinstance(value, str) or len(value) > maximum:
        raise RuntimeError(f"GitHub response field '{field}' is invalid")
    return value.strip() or None


def bounded_integer(payload: dict[str, Any], field: str) -> int:
    value = payload.get(field, 0)
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 2_147_483_647:
        raise RuntimeError(f"GitHub response field '{field}' is invalid")
    return value
