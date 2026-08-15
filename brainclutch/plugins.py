from __future__ import annotations

import hashlib
import ipaddress
import json
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path
from typing import Any, Callable, Iterable
from urllib.parse import urlsplit

from .database import BrainclutchDatabase
from .ingestion import IngestionService
from .models import EdgeInput, EntityInput, ImportedObservation, ImportedRecord, OwnerScope
from .paths import BrainclutchPaths
from .plugin_worker import ADAPTER_REGISTRY

PLUGIN_MANIFEST_VERSION = "brainclutch-plugin-v1"
PLUGIN_OUTPUT_SCHEMA = "brainclutch-evidence-v1"
PLUGIN_ID = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
SAFE_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_.-]*")
SPDX_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9.+-]*")
SECRET_KEY = re.compile(r"(?:secret|token|password|passphrase|api[_-]?key|credential)", re.IGNORECASE)
MAX_MANIFEST_BYTES = 65_536
MAX_PLUGIN_INPUT_BYTES = 16_384
BUILTIN_MANIFEST_PACKAGE = "brainclutch.plugin_manifests"


def _exact_keys(value: dict[str, Any], expected: set[str], context: str) -> None:
    unknown = set(value) - expected
    if unknown:
        raise ValueError(f"{context} contains unsupported field: {sorted(unknown)[0]}")


def _public_destination(value: str) -> str:
    host = value.strip().lower().rstrip(".")
    if not host or len(host) > 253 or "/" in host or "://" in host or "*" in host:
        raise ValueError("plugin destinations must be exact hostnames or public IP addresses")
    try:
        parsed = ipaddress.ip_address(host)
        if not parsed.is_global:
            raise ValueError("plugin destination IP addresses must be public")
        return host
    except ValueError as exc:
        if "must be public" in str(exc):
            raise
    labels = host.split(".")
    if len(labels) < 2 or any(not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) for label in labels):
        raise ValueError("plugin destination is not a valid public hostname")
    if host == "localhost" or host.endswith((".local", ".internal", ".localhost")):
        raise ValueError("plugin destinations cannot target local hosts")
    return host


@dataclass(frozen=True, slots=True)
class PluginManifest:
    id: str
    name: str
    version: str
    plugin_type: str
    adapter_id: str
    inputs: tuple[str, ...]
    network_required: bool
    destinations: tuple[str, ...]
    purpose: str
    secrets: tuple[str, ...]
    output_schema: str
    license_spdx: str
    manifest_version: str = PLUGIN_MANIFEST_VERSION

    @property
    def connector_id(self) -> str:
        return f"plugin-{self.id}"

    @property
    def permissions(self) -> dict[str, Any]:
        return {
            "source_filesystem": False,
            "brainclutch_database": False,
            "filesystem_write": False,
            "external_modify": False,
            "network": self.network_required,
            "secrets": list(self.secrets),
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "manifest_version": self.manifest_version,
            "id": self.id,
            "name": self.name,
            "type": self.plugin_type,
            "version": self.version,
            "adapter": self.adapter_id,
            "inputs": list(self.inputs),
            "network": {
                "required": self.network_required,
                "destinations": list(self.destinations),
                "purpose": self.purpose,
            },
            "permissions": self.permissions,
            "output": {"schema": self.output_schema},
            "license": {"spdx": self.license_spdx},
        }

    @classmethod
    def from_path(cls, path: Path) -> "PluginManifest":
        candidate = Path(path)
        if candidate.is_symlink():
            raise ValueError("plugin manifest symlinks are not accepted")
        source = candidate.resolve(strict=True)
        if not source.is_file() or source.suffix.lower() != ".json":
            raise ValueError("plugin manifests must be regular JSON files")
        raw = source.read_bytes()
        if len(raw) > MAX_MANIFEST_BYTES:
            raise ValueError("plugin manifest exceeds the safety limit")
        try:
            payload = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("plugin manifest is not valid UTF-8 JSON") from exc
        return cls.from_dict(payload)

    @classmethod
    def from_dict(cls, payload: Any) -> "PluginManifest":
        if not isinstance(payload, dict):
            raise ValueError("plugin manifest must be an object")
        _exact_keys(payload, {
            "manifest_version", "id", "name", "type", "version", "adapter", "inputs",
            "network", "permissions", "output", "license",
        }, "plugin manifest")
        if payload.get("manifest_version") != PLUGIN_MANIFEST_VERSION:
            raise ValueError("unsupported plugin manifest version")
        plugin_id = payload.get("id")
        if not isinstance(plugin_id, str) or len(plugin_id) > 64 or not PLUGIN_ID.fullmatch(plugin_id):
            raise ValueError("plugin id must be lowercase kebab-case")
        name = payload.get("name")
        version = payload.get("version")
        plugin_type = payload.get("type")
        adapter_id = payload.get("adapter")
        if not isinstance(name, str) or not name.strip() or len(name) > 120:
            raise ValueError("plugin name is invalid")
        if not isinstance(version, str) or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:[-+][A-Za-z0-9.-]+)?", version):
            raise ValueError("plugin version must use semantic versioning")
        if plugin_type not in {"osint", "research"}:
            raise ValueError("plugin type must be osint or research")
        if not isinstance(adapter_id, str) or len(adapter_id) > 80 or not PLUGIN_ID.fullmatch(adapter_id):
            raise ValueError("plugin adapter id is invalid")
        inputs = payload.get("inputs")
        if not isinstance(inputs, list) or not 1 <= len(inputs) <= 20:
            raise ValueError("plugin inputs must contain between 1 and 20 field names")
        if any(not isinstance(item, str) or not SAFE_NAME.fullmatch(item) for item in inputs) or len(set(inputs)) != len(inputs):
            raise ValueError("plugin input field names must be unique safe identifiers")

        network = payload.get("network")
        if not isinstance(network, dict):
            raise ValueError("plugin network declaration is required")
        _exact_keys(network, {"required", "destinations", "purpose"}, "plugin network declaration")
        required = network.get("required")
        destinations = network.get("destinations")
        purpose = network.get("purpose")
        if not isinstance(required, bool):
            raise ValueError("plugin network.required must be boolean")
        if not isinstance(destinations, list) or len(destinations) > 16 or any(not isinstance(item, str) for item in destinations):
            raise ValueError("plugin destinations must be a bounded array")
        clean_destinations = tuple(dict.fromkeys(_public_destination(item) for item in destinations))
        if required != bool(clean_destinations):
            raise ValueError("network plugins require destinations and offline plugins cannot declare them")
        if not isinstance(purpose, str) or not purpose.strip() or len(purpose) > 500:
            raise ValueError("plugin network purpose is required")

        permissions = payload.get("permissions")
        if not isinstance(permissions, dict):
            raise ValueError("plugin permissions are required")
        _exact_keys(permissions, {
            "source_filesystem", "brainclutch_database", "filesystem_write", "external_modify", "network", "secrets",
        }, "plugin permissions")
        for forbidden in ("source_filesystem", "brainclutch_database", "filesystem_write", "external_modify"):
            if permissions.get(forbidden) is not False:
                raise ValueError(f"plugin permission '{forbidden}' must be false")
        if permissions.get("network") is not required:
            raise ValueError("plugin network permission must match network.required")
        secrets = permissions.get("secrets")
        if not isinstance(secrets, list) or len(secrets) > 10:
            raise ValueError("plugin secret names must be a bounded array")
        if any(not isinstance(item, str) or not SAFE_NAME.fullmatch(item) for item in secrets) or len(set(secrets)) != len(secrets):
            raise ValueError("plugin secret names must be unique safe identifiers")

        output = payload.get("output")
        license_info = payload.get("license")
        if not isinstance(output, dict) or set(output) != {"schema"} or output.get("schema") != PLUGIN_OUTPUT_SCHEMA:
            raise ValueError("plugin output schema must be brainclutch-evidence-v1")
        if not isinstance(license_info, dict) or set(license_info) != {"spdx"}:
            raise ValueError("plugin SPDX license declaration is required")
        spdx = license_info.get("spdx")
        if not isinstance(spdx, str) or not SPDX_ID.fullmatch(spdx):
            raise ValueError("plugin license must be an SPDX identifier")
        return cls(
            id=plugin_id, name=name.strip(), version=version, plugin_type=plugin_type, adapter_id=adapter_id,
            inputs=tuple(inputs), network_required=required, destinations=clean_destinations,
            purpose=purpose.strip(), secrets=tuple(secrets), output_schema=PLUGIN_OUTPUT_SCHEMA, license_spdx=spdx,
        )


def builtin_manifests() -> tuple[PluginManifest, ...]:
    manifests: list[PluginManifest] = []
    root = files(BUILTIN_MANIFEST_PACKAGE)
    for resource in sorted(root.iterdir(), key=lambda item: item.name):
        if not resource.name.endswith(".json"):
            continue
        raw = resource.read_bytes()
        if len(raw) > MAX_MANIFEST_BYTES:
            raise RuntimeError("a built-in plugin manifest exceeds the safety limit")
        try:
            payload = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RuntimeError("a built-in plugin manifest is invalid") from exc
        manifest = PluginManifest.from_dict(payload)
        if manifest.adapter_id not in ADAPTER_REGISTRY:
            raise RuntimeError("a built-in plugin manifest references an unreviewed adapter")
        manifests.append(manifest)
    if len({manifest.id for manifest in manifests}) != len(manifests):
        raise RuntimeError("built-in plugin manifest identifiers must be unique")
    return tuple(manifests)


def builtin_catalog(installed_ids: Iterable[str] = ()) -> list[dict[str, Any]]:
    installed = set(installed_ids)
    return [
        {
            "id": manifest.id,
            "name": manifest.name,
            "version": manifest.version,
            "adapter_id": manifest.adapter_id,
            "inputs": list(manifest.inputs),
            "network_required": manifest.network_required,
            "destinations": list(manifest.destinations),
            "purpose": manifest.purpose,
            "license_spdx": manifest.license_spdx,
            "installed": manifest.id in installed,
            "reviewed_builtin": True,
        }
        for manifest in builtin_manifests()
    ]


class PluginSandbox:
    def __init__(self, paths: BrainclutchPaths, *, timeout_seconds: float = 15.0):
        self.paths = paths
        self.timeout_seconds = min(60.0, max(1.0, timeout_seconds))

    def probe(self) -> dict[str, Any]:
        return self._launch({"operation": "probe", "destinations": []})

    def run(self, manifest: PluginManifest, inputs: dict[str, str], secrets: dict[str, str]) -> dict[str, Any]:
        if manifest.adapter_id not in ADAPTER_REGISTRY:
            raise PermissionError("plugin adapter is not in the reviewed built-in allowlist")
        return self._launch({
            "operation": "run", "adapter_id": manifest.adapter_id, "inputs": inputs,
            "secrets": secrets, "destinations": list(manifest.destinations),
        })

    def _launch(self, request: dict[str, Any]) -> dict[str, Any]:
        package_parent = str(Path(__file__).resolve().parent.parent)
        bootstrap = (
            "import runpy,sys;"
            f"sys.path.insert(0,{package_parent!r});"
            "runpy.run_module('brainclutch.plugin_worker',run_name='__main__')"
        )
        with tempfile.TemporaryDirectory(prefix="plugin-worker-", dir=self.paths.cache) as working:
            environment: dict[str, str] = {
                "BRAINCLUTCH_PLUGIN_SANDBOX": "1",
                "TEMP": working,
                "TMP": working,
            }
            for key in ("SYSTEMROOT", "WINDIR", "COMSPEC", "PATH", "PATHEXT", "LANG"):
                if os.environ.get(key):
                    environment[key] = os.environ[key]
            creation_flags = 0
            if os.name == "nt":
                creation_flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
            completed = subprocess.run(
                [sys.executable, "-I", "-B", "-c", bootstrap],
                input=json.dumps(request, ensure_ascii=False, separators=(",", ":")),
                text=True,
                capture_output=True,
                cwd=working,
                env=environment,
                timeout=self.timeout_seconds,
                check=False,
                shell=False,
                creationflags=creation_flags,
                start_new_session=os.name != "nt",
            )
        if completed.returncode != 0:
            raise RuntimeError(f"plugin worker exited with code {completed.returncode}")
        if len(completed.stdout.encode("utf-8")) > 1_048_576:
            raise RuntimeError("plugin worker output exceeds the safety limit")
        try:
            response = json.loads(completed.stdout)
        except json.JSONDecodeError as exc:
            raise RuntimeError("plugin worker returned invalid JSON") from exc
        if not isinstance(response, dict) or not response.get("ok"):
            raise RuntimeError(str(response.get("error", "plugin worker failed")) if isinstance(response, dict) else "plugin worker failed")
        result = response.get("result")
        if not isinstance(result, dict):
            raise RuntimeError("plugin worker result must be an object")
        return result


class PluginEvidenceNormalizer:
    @classmethod
    def validate(cls, payload: Any, manifest: PluginManifest) -> list[dict[str, Any]]:
        if not isinstance(payload, dict):
            raise ValueError("plugin output must be an object")
        _exact_keys(payload, {"schema", "items"}, "plugin output")
        if payload.get("schema") != PLUGIN_OUTPUT_SCHEMA:
            raise ValueError("plugin output uses an unsupported schema")
        items = payload.get("items")
        if not isinstance(items, list) or len(items) > 100:
            raise ValueError("plugin output items must be a bounded array")
        result = [cls._item(item, manifest) for item in items]
        if sum(len(item["text"]) for item in result) > 500_000:
            raise ValueError("plugin evidence text exceeds the run limit")
        return result

    @classmethod
    def _item(cls, item: Any, manifest: PluginManifest) -> dict[str, Any]:
        if not isinstance(item, dict):
            raise ValueError("plugin evidence items must be objects")
        _exact_keys(item, {
            "source_type", "source_uri", "external_id", "observed_at", "title", "text", "metadata", "entities", "edges",
        }, "plugin evidence item")
        source_type = item.get("source_type")
        source_uri = item.get("source_uri")
        title = item.get("title")
        text = item.get("text")
        if not isinstance(source_type, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", source_type):
            raise ValueError("plugin evidence source_type is invalid")
        if not isinstance(source_uri, str) or len(source_uri) > 2_000:
            raise ValueError("plugin evidence source_uri is invalid")
        parsed = urlsplit(source_uri)
        if manifest.network_required:
            if parsed.scheme != "https" or parsed.username or parsed.password or not parsed.hostname:
                raise ValueError("network plugin evidence must use credential-free HTTPS source URIs")
            if parsed.hostname.lower().rstrip(".") not in manifest.destinations:
                raise ValueError("plugin evidence source URI is outside declared destinations")
        elif parsed.scheme != "plugin" or parsed.hostname != manifest.id:
            raise ValueError("offline plugin evidence must use its plugin:// namespace")
        if not isinstance(title, str) or not title.strip() or len(title) > 500:
            raise ValueError("plugin evidence title is invalid")
        if not isinstance(text, str) or not text.strip() or len(text) > 50_000:
            raise ValueError("plugin evidence text is invalid")
        external_id = item.get("external_id")
        observed_at = item.get("observed_at")
        if external_id is not None and (not isinstance(external_id, str) or len(external_id) > 500):
            raise ValueError("plugin evidence external_id is invalid")
        if observed_at is not None and (not isinstance(observed_at, str) or len(observed_at) > 64):
            raise ValueError("plugin evidence observed_at is invalid")
        metadata = item.get("metadata", {})
        if not isinstance(metadata, dict) or len(json.dumps(metadata, ensure_ascii=False)) > 16_000:
            raise ValueError("plugin evidence metadata is invalid")
        cls._reject_secret_keys(metadata)
        entities = cls._entities(item.get("entities", []))
        edges = cls._edges(item.get("edges", []), len(entities))
        return {
            "source_type": source_type, "source_uri": source_uri, "external_id": external_id,
            "observed_at": observed_at, "title": title.strip(), "text": text.strip(),
            "metadata": metadata, "entities": entities, "edges": edges,
        }

    @classmethod
    def _reject_secret_keys(cls, value: Any) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                if SECRET_KEY.search(str(key)):
                    raise ValueError("plugin output metadata cannot contain secret-like fields")
                cls._reject_secret_keys(item)
        elif isinstance(value, list):
            for item in value:
                cls._reject_secret_keys(item)

    @staticmethod
    def _entities(value: Any) -> list[dict[str, Any]]:
        if not isinstance(value, list) or len(value) > 20:
            raise ValueError("plugin evidence entities must be a bounded array")
        result = []
        for entity in value:
            if not isinstance(entity, dict):
                raise ValueError("plugin entities must be objects")
            _exact_keys(entity, {"type", "name", "aliases", "confidence"}, "plugin entity")
            entity_type = entity.get("type")
            name = entity.get("name")
            aliases = entity.get("aliases", [])
            confidence = entity.get("confidence", 0.5)
            if not isinstance(entity_type, str) or not SAFE_NAME.fullmatch(entity_type):
                raise ValueError("plugin entity type is invalid")
            if not isinstance(name, str) or not name.strip() or len(name) > 300:
                raise ValueError("plugin entity name is invalid")
            if not isinstance(aliases, list) or len(aliases) > 20 or any(not isinstance(alias, str) or len(alias) > 300 for alias in aliases):
                raise ValueError("plugin entity aliases are invalid")
            if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not 0 <= confidence <= 1:
                raise ValueError("plugin entity confidence is invalid")
            result.append({"type": entity_type, "name": name.strip(), "aliases": aliases, "confidence": float(confidence)})
        return result

    @staticmethod
    def _edges(value: Any, entity_count: int) -> list[dict[str, Any]]:
        if not isinstance(value, list) or len(value) > 50:
            raise ValueError("plugin evidence edges must be a bounded array")
        result = []
        for edge in value:
            if not isinstance(edge, dict):
                raise ValueError("plugin edges must be objects")
            _exact_keys(edge, {"from", "to", "relationship", "confidence"}, "plugin edge")
            source = edge.get("from")
            target = edge.get("to")
            relationship = edge.get("relationship")
            confidence = edge.get("confidence", 0.5)
            if isinstance(source, bool) or not isinstance(source, int) or isinstance(target, bool) or not isinstance(target, int):
                raise ValueError("plugin edge endpoints must be entity indexes")
            if source == target or not 0 <= source < entity_count or not 0 <= target < entity_count:
                raise ValueError("plugin edge endpoint is invalid")
            if not isinstance(relationship, str) or not re.fullmatch(r"[A-Z][A-Z0-9_]{0,63}", relationship):
                raise ValueError("plugin edge relationship is invalid")
            if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not 0 <= confidence <= 1:
                raise ValueError("plugin edge confidence is invalid")
            result.append({"from": source, "to": target, "relationship": relationship, "confidence": float(confidence)})
        return result


class PluginService:
    def __init__(self, database: BrainclutchDatabase, paths: BrainclutchPaths,
                 *, runner: Callable[[PluginManifest, dict[str, str], dict[str, str]], dict[str, Any]] | None = None,
                 secret_provider: Callable[[PluginManifest, str], str] | None = None):
        self.database = database
        self.paths = paths
        self.sandbox = PluginSandbox(paths)
        self.runner = runner or self.sandbox.run
        self.secret_provider = secret_provider or self._environment_secret

    def install(self, manifest_path: Path) -> dict[str, Any]:
        return self._install_manifest(PluginManifest.from_path(manifest_path))

    def install_builtin(self, plugin_id: str) -> dict[str, Any]:
        if not isinstance(plugin_id, str) or not PLUGIN_ID.fullmatch(plugin_id):
            raise ValueError("built-in plugin id is invalid")
        matches = [manifest for manifest in builtin_manifests() if manifest.id == plugin_id]
        if not matches:
            raise ValueError("built-in plugin is not in the reviewed catalog")
        return self._install_manifest(matches[0])

    def catalog(self) -> list[dict[str, Any]]:
        installed = {item["id"] for item in self.database.plugins_snapshot(run_limit=0, event_limit=0)["plugins"]}
        return builtin_catalog(installed)

    def snapshot(self, *, run_limit: int = 25, event_limit: int = 50) -> dict[str, Any]:
        snapshot = self.database.plugins_snapshot(run_limit=run_limit, event_limit=event_limit)
        snapshot["catalog"] = builtin_catalog(item["id"] for item in snapshot["plugins"])
        return snapshot

    def _install_manifest(self, manifest: PluginManifest) -> dict[str, Any]:
        created = self.database.install_plugin(manifest)
        directory = self.paths.plugins / manifest.id
        directory.mkdir(parents=True, exist_ok=True)
        destination = directory / "manifest.json"
        encoded = json.dumps(manifest.to_dict(), ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        if destination.exists() and destination.read_text(encoding="utf-8") != encoded:
            raise RuntimeError("installed plugin manifest copy does not match its immutable database record")
        if not destination.exists():
            destination.write_text(encoded, encoding="utf-8")
        return {"installed": created, "plugin": self.database.plugin_record(manifest.id)}

    def grant(self, plugin_id: str, *, allow_network: bool) -> dict[str, Any]:
        manifest = self._manifest(plugin_id)
        if manifest.network_required and not allow_network:
            raise PermissionError("network permission requires the explicit --allow-network flag")
        if not manifest.network_required and allow_network:
            raise ValueError("offline plugins cannot be granted network access")
        self.database.record_plugin_permission(plugin_id, action="granted", permissions=manifest.permissions)
        return self.database.plugin_record(plugin_id) or {}

    def revoke(self, plugin_id: str) -> dict[str, Any]:
        manifest = self._manifest(plugin_id)
        self.database.record_plugin_permission(plugin_id, action="revoked", permissions=manifest.permissions)
        return self.database.plugin_record(plugin_id) or {}

    def enable(self, plugin_id: str, enabled: bool) -> dict[str, Any]:
        self._manifest(plugin_id)
        self.database.set_plugin_enabled(plugin_id, enabled)
        return self.database.plugin_record(plugin_id) or {}

    def run(self, plugin_id: str, inputs: dict[str, Any]) -> dict[str, Any]:
        manifest = self._manifest(plugin_id)
        clean_inputs = self._inputs(manifest, inputs)
        record = self.database.plugin_record(plugin_id) or {}
        permission = record.get("permission_event")
        summary = {
            "fields": sorted(clean_inputs),
            "field_lengths": {key: len(value) for key, value in clean_inputs.items()},
        }
        run_id = self.database.start_plugin_run(
            plugin_id, input_summary=summary, permission_snapshot=manifest.permissions,
            network_access=manifest.network_required,
        )
        runner_started = False
        try:
            if not record.get("enabled"):
                raise PermissionError("plugin is disabled")
            if not permission or permission.get("action") != "granted" or permission.get("permissions") != manifest.permissions:
                raise PermissionError("plugin permissions are missing, revoked, or stale")
            mode = self.database.get_settings().get("network_mode", "offline")
            if manifest.network_required and mode != "research":
                raise PermissionError("network plugins are blocked while Brainclutch is in Offline Mode")
            secrets = {name: self.secret_provider(manifest, name) for name in manifest.secrets}
            runner_started = True
            payload = self.runner(manifest, clean_inputs, secrets)
            items = PluginEvidenceNormalizer.validate(payload, manifest)
            stored = self._store(manifest, run_id, items)
            if manifest.network_required:
                self._network_events(manifest, run_id, "succeeded", clean_inputs, stored["records_created"])
            self.database.finish_plugin_run(
                run_id, status="succeeded", result_count=len(items), output_summary=stored,
                external_transmission=manifest.network_required,
            )
            return {"run_id": run_id, "status": "succeeded", **stored}
        except PermissionError as exc:
            self.database.finish_plugin_run(run_id, status="denied", error=str(exc), external_transmission=False)
            raise
        except Exception as exc:
            if manifest.network_required and runner_started:
                self._network_events(manifest, run_id, "failed", clean_inputs, 0)
            self.database.finish_plugin_run(
                run_id, status="failed", error=f"{type(exc).__name__}: {exc}",
                external_transmission=manifest.network_required and runner_started,
            )
            raise

    def _store(self, manifest: PluginManifest, run_id: str, items: list[dict[str, Any]]) -> dict[str, int]:
        ingestion = IngestionService(self.database, self.paths)
        records_created = observations_created = entities_created = edges_created = 0
        for item in items:
            evidence_payload = json.dumps(item, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
            digest = hashlib.sha256(evidence_payload).hexdigest()
            evidence_path = ingestion._write_evidence(manifest.connector_id, digest, ".json", evidence_payload)
            mentions = [entity["name"] for entity in item["entities"]]
            record = ImportedRecord(
                connector_id=manifest.connector_id,
                source_type=item["source_type"],
                source_uri=item["source_uri"],
                title=item["title"],
                summary=item["text"][:1_000],
                content_hash=digest,
                evidence_bytes=evidence_payload,
                evidence_extension=".json",
                observations=(ImportedObservation(
                    text=item["text"], timestamp=item["observed_at"],
                    structured_metadata={"plugin_id": manifest.id, "plugin_run_id": run_id, **item["metadata"]},
                    entity_mentions=mentions,
                ),),
                external_id=item["external_id"],
                original_timestamp=item["observed_at"],
                session_id=run_id,
                raw_metadata={"plugin_id": manifest.id, "plugin_run_id": run_id},
                owner_scope=OwnerScope.PUBLIC if manifest.network_required else OwnerScope.PRIVATE,
                network_origin=manifest.network_required,
            )
            source_id, created, observation_count = self.database.store_imported_record(record, evidence_path)
            records_created += int(created)
            observations_created += observation_count
            if not created:
                continue
            with self.database.connect(readonly=True) as connection:
                evidence_ids = [row["id"] for row in connection.execute(
                    "SELECT id FROM observations WHERE source_record_id=? ORDER BY created_at", (source_id,),
                )]
            entity_ids = []
            for entity in item["entities"]:
                entity_ids.append(self.database.add_entity(EntityInput(
                    type=entity["type"], canonical_name=entity["name"], aliases=entity["aliases"],
                    properties={"plugin_id": manifest.id, "identity_unconfirmed": True},
                    confidence=entity["confidence"],
                ), evidence_ids))
                entities_created += 1
            for edge in item["edges"]:
                self.database.add_edge(EdgeInput(
                    from_entity_id=entity_ids[edge["from"]], relationship=edge["relationship"],
                    to_entity_id=entity_ids[edge["to"]], confidence=edge["confidence"],
                    properties={"plugin_id": manifest.id},
                ), evidence_ids)
                edges_created += 1
        return {
            "records_created": records_created,
            "observations_created": observations_created,
            "entities_created": entities_created,
            "edges_created": edges_created,
        }

    def _network_events(self, manifest: PluginManifest, run_id: str, status: str,
                        inputs: dict[str, str], results_stored: int) -> None:
        disclosure = {"fields": sorted(inputs), "secret_names": list(manifest.secrets), "values_logged": False}
        for destination in manifest.destinations:
            self.database.record_network_event(
                plugin_id=manifest.id, destination=destination, purpose=manifest.purpose,
                input_category=", ".join(sorted(inputs)), plugin_run_id=run_id, status=status,
                data_sent=disclosure, results_stored=results_stored,
            )

    def _manifest(self, plugin_id: str) -> PluginManifest:
        if not isinstance(plugin_id, str) or not PLUGIN_ID.fullmatch(plugin_id):
            raise ValueError("plugin id is invalid")
        record = self.database.plugin_record(plugin_id)
        if record is None:
            raise ValueError("plugin is not installed")
        return PluginManifest.from_dict(record["manifest"])

    @staticmethod
    def _inputs(manifest: PluginManifest, inputs: dict[str, Any]) -> dict[str, str]:
        if not isinstance(inputs, dict) or set(inputs) != set(manifest.inputs):
            raise ValueError("plugin inputs must exactly match the manifest fields")
        result = {}
        for key, value in inputs.items():
            if not isinstance(value, str) or not value.strip() or len(value) > 500:
                raise ValueError(f"plugin input '{key}' is invalid")
            result[key] = value.strip()
        if len(json.dumps(result, ensure_ascii=False)) > MAX_PLUGIN_INPUT_BYTES:
            raise ValueError("plugin inputs exceed the safety limit")
        return result

    @staticmethod
    def _environment_secret(manifest: PluginManifest, name: str) -> str:
        key = f"BRAINCLUTCH_PLUGIN_{manifest.id}_{name}".upper().replace("-", "_").replace(".", "_")
        value = os.environ.get(key)
        if value is None:
            raise PermissionError(f"declared plugin secret is unavailable: {name}")
        if len(value) > 4_096:
            raise ValueError("plugin secret exceeds the safety limit")
        return value
