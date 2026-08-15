from __future__ import annotations

import inspect
import unittest
from importlib.resources import files

from brainclutch.connectors import BrainclutchConnector, ConnectorManifest


class ConnectorContractTests(unittest.TestCase):
    def test_contract_exposes_reads_but_no_source_mutations(self) -> None:
        methods = {name for name, _ in inspect.getmembers(BrainclutchConnector, inspect.isfunction)}
        self.assertTrue({"validate", "enumerate", "read", "health_check"} <= methods)
        self.assertTrue({"write", "update", "delete", "send", "publish"}.isdisjoint(methods))

    def test_manifest_rejects_source_mutation_permissions(self) -> None:
        with self.assertRaisesRegex(ValueError, "mutation"):
            ConnectorManifest(
                id="unsafe",
                name="Unsafe",
                version="1.0.0",
                network_required=False,
                filesystem_read=True,
                filesystem_write=True,
            )

    def test_shipped_manifests_declare_offline_read_only_permissions(self) -> None:
        manifest_root = files("brainclutch.connector_manifests")
        manifests = [item.read_text(encoding="utf-8") for item in manifest_root.iterdir() if item.suffix == ".yaml"]
        self.assertGreaterEqual(len(manifests), 4)
        for manifest in manifests:
            self.assertIn("required: false", manifest)
            self.assertIn("filesystem_write: false", manifest)
            self.assertIn("network: false", manifest)
            self.assertIn("external_modify: false", manifest)


if __name__ == "__main__":
    unittest.main()
