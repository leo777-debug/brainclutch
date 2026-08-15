from __future__ import annotations

import asyncio
import ipaddress
import json
import socket
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

LOOPBACK_NAMES = frozenset({"localhost", "127.0.0.1", "::1"})
MAX_RESPONSE_BYTES = 16 * 1024 * 1024


class LocalModelError(RuntimeError):
    pass


def validate_loopback_url(value: str) -> str:
    parsed = urlparse(value)
    if parsed.scheme != "http" or not parsed.hostname or parsed.hostname.lower() not in LOOPBACK_NAMES:
        raise ValueError("local model endpoint must be an http loopback URL")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("local model endpoint cannot contain credentials, query, or fragment")
    try:
        addresses = socket.getaddrinfo(parsed.hostname, parsed.port or 80, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise ValueError("local model endpoint hostname could not be resolved") from exc
    if not addresses or any(not ipaddress.ip_address(item[4][0]).is_loopback for item in addresses):
        raise ValueError("local model endpoint must resolve only to loopback addresses")
    return value.rstrip("/")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> None:
        return None


@dataclass(frozen=True, slots=True)
class ProviderHealth:
    provider: str
    endpoint: str
    models: tuple[str, ...]


class LocalModelProvider:
    name = "local"

    def __init__(self, endpoint: str, *, timeout: float = 120.0):
        self.endpoint = validate_loopback_url(endpoint)
        self.timeout = timeout
        self._opener = urllib.request.build_opener(_NoRedirect())

    def _url(self, path: str) -> str:
        base_path = urlparse(self.endpoint).path.rstrip("/")
        if base_path == "/v1" and path.startswith("/v1/"):
            path = path[3:]
        return f"{self.endpoint}{path}"

    def _request_sync(self, method: str, path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(self._url(path), data=data, method=method)
        request.add_header("Accept", "application/json")
        if data is not None:
            request.add_header("Content-Type", "application/json")
        try:
            with self._opener.open(request, timeout=self.timeout) as response:
                body = response.read(MAX_RESPONSE_BYTES + 1)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            if isinstance(exc, urllib.error.HTTPError):
                exc.close()
            raise LocalModelError(f"local model request failed: {exc}") from exc
        if len(body) > MAX_RESPONSE_BYTES:
            raise LocalModelError("local model response exceeded the safety limit")
        try:
            result = json.loads(body)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise LocalModelError("local model returned invalid JSON") from exc
        if not isinstance(result, dict):
            raise LocalModelError("local model returned an unexpected response")
        return result

    async def _request(self, method: str, path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        return await asyncio.to_thread(self._request_sync, method, path, payload)

    async def health_check(self) -> ProviderHealth:
        raise NotImplementedError

    async def generate(self, model: str, messages: list[dict[str, str]], schema: dict[str, Any] | None = None) -> str:
        raise NotImplementedError

    async def embed(self, model: str, text: str) -> list[float]:
        raise NotImplementedError


class OllamaProvider(LocalModelProvider):
    name = "ollama"

    async def health_check(self) -> ProviderHealth:
        data = await self._request("GET", "/api/tags")
        models = tuple(item["name"] for item in data.get("models", []) if isinstance(item, dict) and isinstance(item.get("name"), str))
        return ProviderHealth(self.name, self.endpoint, models)

    async def generate(self, model: str, messages: list[dict[str, str]], schema: dict[str, Any] | None = None) -> str:
        payload: dict[str, Any] = {"model": model, "messages": messages, "stream": False, "think": False}
        if schema is not None:
            payload["format"] = schema
        data = await self._request("POST", "/api/chat", payload)
        content = data.get("message", {}).get("content") if isinstance(data.get("message"), dict) else None
        if not isinstance(content, str):
            raise LocalModelError("Ollama response did not contain message content")
        return content

    async def embed(self, model: str, text: str) -> list[float]:
        data = await self._request("POST", "/api/embed", {"model": model, "input": text})
        embeddings = data.get("embeddings")
        if not isinstance(embeddings, list) or not embeddings or not isinstance(embeddings[0], list):
            raise LocalModelError("Ollama response did not contain an embedding")
        return embeddings[0]


class OpenAICompatibleLocalProvider(LocalModelProvider):
    name = "openai-compatible"

    async def health_check(self) -> ProviderHealth:
        data = await self._request("GET", "/v1/models")
        models = tuple(item["id"] for item in data.get("data", []) if isinstance(item, dict) and isinstance(item.get("id"), str))
        return ProviderHealth(self.name, self.endpoint, models)

    async def generate(self, model: str, messages: list[dict[str, str]], schema: dict[str, Any] | None = None) -> str:
        payload: dict[str, Any] = {"model": model, "messages": messages, "stream": False, "temperature": 0}
        if schema is not None:
            payload["response_format"] = {"type": "json_schema", "json_schema": {"name": "brainclutch_result", "strict": True, "schema": schema}}
        data = await self._request("POST", "/v1/chat/completions", payload)
        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LocalModelError("local OpenAI-compatible response did not contain message content") from exc
        if not isinstance(content, str):
            raise LocalModelError("local OpenAI-compatible response content was not text")
        return content

    async def embed(self, model: str, text: str) -> list[float]:
        data = await self._request("POST", "/v1/embeddings", {"model": model, "input": text})
        try:
            return data["data"][0]["embedding"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LocalModelError("local OpenAI-compatible response did not contain an embedding") from exc


def create_provider(name: str, endpoint: str, *, timeout: float = 120.0) -> LocalModelProvider:
    if name == "ollama":
        return OllamaProvider(endpoint, timeout=timeout)
    if name == "openai-compatible":
        return OpenAICompatibleLocalProvider(endpoint, timeout=timeout)
    raise ValueError("provider must be ollama or openai-compatible")
