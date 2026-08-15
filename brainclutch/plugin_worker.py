from __future__ import annotations

import importlib
import ipaddress
import json
import os
import socket
import sys
from pathlib import Path
from typing import Any, Callable

MAX_REQUEST_BYTES = 262_144
MAX_RESPONSE_BYTES = 1_048_576

# Only source-reviewed, built-in modules may execute. Manifests can select one
# of these stable identifiers but can never provide a module or command path.
ADAPTER_REGISTRY: dict[str, str] = {
    "github-public-profile-v1": "brainclutch.plugin_adapters.github_profile",
    "github-public-repository-v1": "brainclutch.plugin_adapters.github_repository",
}


def _resource_limits() -> None:
    try:
        import resource

        resource.setrlimit(resource.RLIMIT_CPU, (10, 10))
        resource.setrlimit(resource.RLIMIT_FSIZE, (1_048_576, 1_048_576))
        if hasattr(resource, "RLIMIT_AS"):
            resource.setrlimit(resource.RLIMIT_AS, (268_435_456, 268_435_456))
        if hasattr(resource, "RLIMIT_NPROC"):
            resource.setrlimit(resource.RLIMIT_NPROC, (1, 1))
    except (ImportError, OSError, ValueError):
        # Windows and some constrained Unix hosts rely on the parent timeout and
        # the reviewed-adapter allowlist instead.
        pass


def _install_network_guard(destinations: list[str]) -> None:
    allowed_hosts = {item.lower().rstrip(".") for item in destinations}
    allowed_ips: set[str] = set()
    original_getaddrinfo = socket.getaddrinfo
    original_connect = socket.socket.connect

    def checked_getaddrinfo(host: Any, *args: Any, **kwargs: Any) -> Any:
        normalized = str(host).lower().rstrip(".")
        if normalized not in allowed_hosts:
            raise PermissionError(f"plugin network destination is not declared: {normalized}")
        rows = original_getaddrinfo(host, *args, **kwargs)
        safe_rows = []
        for row in rows:
            address = row[4][0]
            parsed = ipaddress.ip_address(address)
            if not parsed.is_global:
                raise PermissionError("plugin destination resolved to a non-public address")
            allowed_ips.add(address)
            safe_rows.append(row)
        return safe_rows

    def checked_connect(sock: socket.socket, address: Any) -> Any:
        host = str(address[0]).lower().rstrip(".") if isinstance(address, tuple) and address else ""
        if host not in allowed_hosts and host not in allowed_ips:
            raise PermissionError("plugin socket destination is outside its manifest")
        return original_connect(sock, address)

    socket.getaddrinfo = checked_getaddrinfo  # type: ignore[assignment]
    socket.socket.connect = checked_connect  # type: ignore[assignment]


def _adapter(adapter_id: str) -> Callable[[dict[str, str], dict[str, str]], dict[str, Any]]:
    module_name = ADAPTER_REGISTRY.get(adapter_id)
    if module_name is None:
        raise PermissionError("plugin adapter is not in the reviewed built-in allowlist")
    module = importlib.import_module(module_name)
    run = getattr(module, "run", None)
    if not callable(run):
        raise RuntimeError("registered plugin adapter has no callable run function")
    return run


def execute(request: dict[str, Any]) -> dict[str, Any]:
    destinations = request.get("destinations", [])
    if not isinstance(destinations, list) or any(not isinstance(item, str) for item in destinations):
        raise ValueError("sandbox destinations must be an array of hostnames")
    _resource_limits()
    _install_network_guard(destinations)
    operation = request.get("operation")
    if operation == "probe":
        blocked = False
        try:
            socket.create_connection(("example.invalid", 80), timeout=0.01)
        except PermissionError:
            blocked = True
        return {
            "sandbox": "constrained-python-worker-v1",
            "cwd": str(Path.cwd()),
            "environment_keys": sorted(os.environ),
            "network_blocked": blocked,
            "database_path_present": "BRAINCLUTCH_HOME" in os.environ or "BRAINCLUTCH_DATABASE" in os.environ,
        }
    if operation != "run":
        raise ValueError("unsupported plugin worker operation")
    inputs = request.get("inputs")
    secrets = request.get("secrets", {})
    if not isinstance(inputs, dict) or any(not isinstance(key, str) or not isinstance(value, str) for key, value in inputs.items()):
        raise ValueError("plugin inputs must be string fields")
    if not isinstance(secrets, dict) or any(not isinstance(key, str) or not isinstance(value, str) for key, value in secrets.items()):
        raise ValueError("plugin secrets must be string fields")
    return _adapter(str(request.get("adapter_id", "")))(inputs, secrets)


def main() -> int:
    raw = sys.stdin.buffer.read(MAX_REQUEST_BYTES + 1)
    if len(raw) > MAX_REQUEST_BYTES:
        raise SystemExit("plugin worker request exceeds the safety limit")
    try:
        request = json.loads(raw)
        if not isinstance(request, dict):
            raise ValueError("plugin worker request must be an object")
        response = {"ok": True, "result": execute(request)}
    except Exception as exc:
        response = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    encoded = json.dumps(response, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(encoded) > MAX_RESPONSE_BYTES:
        encoded = b'{"ok":false,"error":"plugin worker response exceeds the safety limit"}'
    sys.stdout.buffer.write(encoded)
    sys.stdout.buffer.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
