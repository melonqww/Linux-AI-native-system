"""Manifest validation and dependency-aware Registry tests."""

import json
import shutil
import unittest
from pathlib import Path
from uuid import uuid4

from ai_native_capabilities import CapabilityRegistry, ManifestValidationError, ModuleState
from ai_native_capabilities.manifest import load_manifest, manifest_to_dict, validate_manifest


PROJECT_ROOT = Path(__file__).resolve().parents[3]


def manifest_payload(
    module_id: str,
    *,
    dependencies: list[str] | None = None,
    default_enabled: bool = True,
) -> dict[str, object]:
    return {
        "schema_version": 2,
        "module_id": module_id,
        "display_name": module_id,
        "description": f"Test module {module_id}",
        "module_version": "1.0.0",
        "core_api": "1",
        "capabilities": [
            {
                "id": f"{module_id}.run",
                "description": f"Run {module_id}.",
                "input_schema": {
                    "type": "object",
                    "properties": {},
                    "required": [],
                    "additionalProperties": False,
                },
                "requested_permissions": [],
                "user_intent": {
                    "operation": "run_test",
                    "description": f"Run {module_id} for the user.",
                    "examples": [f"run {module_id}"],
                },
            }
        ],
        "dependencies": dependencies or [],
        "optional_dependencies": [],
        "requested_permissions": [],
        "lifecycle": "on-demand",
        "resource_class": "tiny",
        "default_enabled": default_enabled,
        "entrypoint": {
            "kind": "python-package",
            "module": "test_module",
            "python_path": "src",
        },
    }


class RegistryTestCase(unittest.TestCase):
    def setUp(self) -> None:
        temporary_root = PROJECT_ROOT / "tmp" / "capability-registry-tests"
        self.base = temporary_root / str(uuid4())
        self.base.mkdir(parents=True)
        self.database = self.base / "registry.sqlite3"
        self.registry = CapabilityRegistry(self.database)

    def tearDown(self) -> None:
        shutil.rmtree(self.base, ignore_errors=True)

    def write_manifest(self, payload: dict[str, object], directory_name: str | None = None) -> Path:
        module_id = str(payload["module_id"])
        module_root = self.base / (directory_name or module_id.replace(".", "-"))
        (module_root / "src").mkdir(parents=True)
        path = module_root / "module.json"
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return path


class ManifestValidationTests(RegistryTestCase):
    def test_rejects_unknown_fields(self) -> None:
        payload = manifest_payload("test.module")
        payload["unexpected"] = "unsafe"
        path = self.write_manifest(payload)

        with self.assertRaises(ManifestValidationError):
            load_manifest(path)

    def test_rejects_entrypoint_path_escape(self) -> None:
        payload = manifest_payload("test.module")
        entrypoint = payload["entrypoint"]
        assert isinstance(entrypoint, dict)
        entrypoint["python_path"] = "../outside"
        path = self.write_manifest(payload)

        with self.assertRaises(ManifestValidationError):
            load_manifest(path)

    def test_rejects_legacy_flat_capability_list(self) -> None:
        payload = manifest_payload("test.module")
        payload["schema_version"] = 1
        payload["capabilities"] = ["test.module.run"]
        path = self.write_manifest(payload)

        with self.assertRaisesRegex(ManifestValidationError, "schema_version must be 2"):
            load_manifest(path)

    def test_rejects_open_input_schema(self) -> None:
        payload = manifest_payload("test.module")
        capabilities = payload["capabilities"]
        assert isinstance(capabilities, list)
        capability = capabilities[0]
        assert isinstance(capability, dict)
        schema = capability["input_schema"]
        assert isinstance(schema, dict)
        schema["additionalProperties"] = True
        path = self.write_manifest(payload)

        with self.assertRaisesRegex(ManifestValidationError, "closed object schema"):
            load_manifest(path)

    def test_rejects_capability_permission_not_declared_by_module(self) -> None:
        payload = manifest_payload("test.module")
        capabilities = payload["capabilities"]
        assert isinstance(capabilities, list)
        capability = capabilities[0]
        assert isinstance(capability, dict)
        capability["requested_permissions"] = ["filesystem.write-content"]
        path = self.write_manifest(payload)

        with self.assertRaisesRegex(ManifestValidationError, "absent from module"):
            load_manifest(path)

    def test_manifest_contract_round_trips_without_losing_intent(self) -> None:
        payload = manifest_payload("test.module")
        capability = payload["capabilities"][0]
        capability["input_schema"]["properties"]["label"] = {"type": "string"}
        capability["user_intent"]["preserved_arguments"] = ["label"]
        manifest = validate_manifest(payload)
        restored = validate_manifest(manifest_to_dict(manifest))

        self.assertEqual(restored, manifest)
        self.assertEqual(restored.capability_ids, ("test.module.run",))
        self.assertEqual(restored.intent_routes[0].operation, "run_test")
        self.assertEqual(restored.intent_routes[0].preserved_arguments, ("label",))

    def test_rejects_preserved_argument_absent_from_operation_schema(self) -> None:
        payload = manifest_payload("test.module")
        payload["capabilities"][0]["user_intent"]["preserved_arguments"] = [
            "invented"
        ]

        with self.assertRaisesRegex(
            ManifestValidationError, "must name input properties"
        ):
            validate_manifest(payload)

    def test_project_first_party_manifests_are_valid(self) -> None:
        storage = load_manifest(PROJECT_ROOT / "services" / "storage-catalog" / "module.json")
        index = load_manifest(PROJECT_ROOT / "services" / "indexer" / "module.json")

        self.assertEqual(storage.module_id, "storage.catalog")
        self.assertEqual(index.dependencies, ("storage.catalog",))


class CapabilityRegistryTests(RegistryTestCase):
    def test_new_module_publishes_contract_and_intent_without_core_mapping(self) -> None:
        path = self.write_manifest(manifest_payload("thirdparty.notes"))

        report = self.registry.sync([path])

        self.assertEqual(report.issues, ())
        contract = self.registry.capability_contracts()[0]
        self.assertEqual(contract.capability_id, "thirdparty.notes.run")
        self.assertEqual(contract.user_intent.operation, "run_test")
        self.assertEqual(self.registry.intent_routes()[0], contract.user_intent)

    def test_registers_first_party_modules_and_publishes_capabilities(self) -> None:
        report = self.registry.sync([PROJECT_ROOT / "services"])

        self.assertEqual(report.scanned, 4)
        self.assertEqual(report.registered, 4)
        self.assertEqual(report.issues, ())
        self.assertEqual(
            [module.state for module in self.registry.list_modules()],
            [
                ModuleState.ENABLED,
                ModuleState.ENABLED,
                ModuleState.ENABLED,
                ModuleState.ENABLED,
            ],
        )
        providers = self.registry.providers("documents.text.search")
        self.assertEqual([provider.module_id for provider in providers], ["documents.index"])

    def test_registers_complete_first_party_module_set(self) -> None:
        report = self.registry.sync([PROJECT_ROOT / "services", PROJECT_ROOT / "modules"])

        expected_module_ids = [
            "browser.navigation",
            "desktop.applications",
            "documents.index",
            "documents.ocr",
            "documents.pdf",
            "documents.query",
            "files.operations",
            "model.ollama",
            "provider.ollama",
            "security.center",
            "software.manager",
            "storage.catalog",
            "storage.watch",
            "system.monitor",
            "system.updates",
        ]

        self.assertEqual(report.scanned, len(expected_module_ids))
        self.assertEqual(report.issues, ())
        self.assertEqual(
            [module.manifest.module_id for module in self.registry.list_modules()],
            expected_module_ids,
        )
        self.assertIn("documents.pdf.extract", self.registry.available_capabilities())
        self.assertIn("documents.ocr.extract", self.registry.available_capabilities())
        self.assertIn("browser.search.plan", self.registry.available_capabilities())
        self.assertIn("storage.index.status", self.registry.available_capabilities())
        self.assertIn("system.monitor.snapshot", self.registry.available_capabilities())
        self.assertIn("system.updates.check", self.registry.available_capabilities())
        self.assertIn("model.local.ensure", self.registry.available_capabilities())
        self.assertIn("model.catalog.read", self.registry.available_capabilities())
        self.assertIn("model.catalog.respond", self.registry.available_capabilities())
        self.assertIn("provider.ollama.status", self.registry.available_capabilities())
        self.assertIn("provider.ollama.respond", self.registry.available_capabilities())
        self.assertIn("software.catalog.read", self.registry.available_capabilities())
        self.assertIn("software.tasks.read", self.registry.available_capabilities())
        self.assertIn("software.backups.read", self.registry.available_capabilities())
        self.assertIn("software.install.prepare", self.registry.available_capabilities())
        self.assertIn("software.install.commit", self.registry.available_capabilities())
        self.assertIn("software.remove.prepare", self.registry.available_capabilities())
        self.assertIn("software.remove.commit", self.registry.available_capabilities())
        self.assertIn("software.tasks.control", self.registry.available_capabilities())
        self.assertIn("documents.query.search", self.registry.available_capabilities())
        self.assertIn("files.items.move", self.registry.available_capabilities())
        self.assertIn(
            "security.module.status",
            self.registry.available_capabilities(),
        )
        self.assertIn(
            "security.files.scan",
            self.registry.available_capabilities(),
        )
        self.assertIn(
            "security.scan.run",
            self.registry.available_capabilities(),
        )
        self.assertIn(
            "security.findings.list",
            self.registry.available_capabilities(),
        )
        self.assertIn(
            "security.posture.scan",
            self.registry.available_capabilities(),
        )
        for capability_id in (
            "security.quarantine.list",
            "security.quarantine.prepare",
            "security.quarantine.commit",
            "security.quarantine.restore",
        ):
            self.assertIn(capability_id, self.registry.available_capabilities())

    def test_enabled_modules_publish_declarative_intent_routes(self) -> None:
        self.registry.sync([PROJECT_ROOT / "services", PROJECT_ROOT / "modules"])

        routes = self.registry.intent_routes()
        by_operation = {route.operation: route for route in routes}
        self.assertIn("search_documents", by_operation)
        self.assertIn("copy_results", by_operation)
        self.assertEqual(
            by_operation["search_documents"].capability_id,
            "documents.query.search",
        )

        self.registry.set_enabled("documents.query", False)
        self.assertNotIn(
            "search_documents",
            {route.operation for route in self.registry.intent_routes()},
        )

    def test_enabled_modules_publish_complete_capability_contracts(self) -> None:
        self.registry.sync([PROJECT_ROOT / "services", PROJECT_ROOT / "modules"])

        contracts = self.registry.capability_contracts()
        by_id = {contract.capability_id: contract for contract in contracts}
        search = by_id["documents.query.search"]
        self.assertEqual(search.input_schema["type"], "object")
        self.assertFalse(search.input_schema["additionalProperties"])
        self.assertEqual(search.user_intent.operation, "search_documents")
        self.assertEqual(
            search.input_schema["properties"]["sort_by"]["enum"],
            ["name_asc", "size_desc"],
        )
        self.assertNotIn("default", search.input_schema["properties"]["sort_by"])
        storage_search = by_id["storage.catalog.search"]
        self.assertNotIn(
            "default", storage_search.input_schema["properties"]["sort_by"]
        )
        self.assertEqual(search.input_schema["properties"]["limit"]["maximum"], 100)
        self.assertIn("sort_by=size_desc", search.user_intent.description)
        security_scan = by_id["security.files.scan"]
        self.assertEqual(
            set(security_scan.input_schema["properties"]),
            {"resource_id", "relative_path"},
        )
        self.assertEqual(
            set(security_scan.input_schema["required"]),
            {"resource_id", "relative_path"},
        )
        self.assertFalse(security_scan.input_schema["additionalProperties"])
        security_profile = by_id["security.scan.run"]
        self.assertEqual(
            set(security_profile.input_schema["required"]),
            {"resource_id", "mode"},
        )
        self.assertEqual(
            set(security_profile.input_schema["properties"]),
            {"resource_id", "relative_path", "mode"},
        )
        self.assertEqual(
            security_profile.input_schema["properties"]["mode"]["enum"],
            ["quick", "full"],
        )
        security_findings = by_id["security.findings.list"]
        self.assertEqual(
            set(security_findings.input_schema["properties"]),
            {"state", "limit"},
        )
        self.assertFalse(security_findings.input_schema["additionalProperties"])
        security_posture = by_id["security.posture.scan"]
        self.assertEqual(security_posture.input_schema["properties"], {})
        self.assertEqual(security_posture.input_schema["required"], [])
        self.assertFalse(security_posture.input_schema["additionalProperties"])
        self.assertEqual(
            set(by_id["security.quarantine.list"].input_schema["properties"]),
            {"state", "limit"},
        )
        self.assertEqual(
            set(by_id["security.quarantine.prepare"].input_schema["required"]),
            {"finding_id"},
        )
        for capability_id in (
            "security.quarantine.commit",
            "security.quarantine.restore",
        ):
            self.assertEqual(
                set(by_id[capability_id].input_schema["required"]),
                {"quarantine_id"},
            )

        self.registry.set_enabled("documents.query", False)
        self.assertNotIn(
            "documents.query.search",
            {item.capability_id for item in self.registry.capability_contracts()},
        )

    def test_disabling_dependency_makes_dependent_module_unavailable(self) -> None:
        self.registry.sync([PROJECT_ROOT / "services"])

        storage = self.registry.set_enabled("storage.catalog", False)
        documents = self.registry.get_module("documents.index")

        self.assertEqual(storage.state, ModuleState.DISABLED)
        self.assertEqual(documents.state, ModuleState.UNAVAILABLE)
        self.assertEqual(documents.state_reason, "dependency_not_enabled:storage.catalog")
        self.assertNotIn("documents.text.search", self.registry.available_capabilities())

        self.registry.set_enabled("storage.catalog", True)
        self.assertEqual(self.registry.get_module("documents.index").state, ModuleState.ENABLED)

    def test_user_choice_survives_manifest_resync(self) -> None:
        self.registry.sync([PROJECT_ROOT / "services"])
        self.registry.set_enabled("documents.index", False)

        self.registry.sync([PROJECT_ROOT / "services"])

        documents = self.registry.get_module("documents.index")
        self.assertFalse(documents.desired_enabled)
        self.assertEqual(documents.state, ModuleState.DISABLED)

    def test_quarantine_removes_module_and_dependents_from_available_capabilities(self) -> None:
        self.registry.sync([PROJECT_ROOT / "services"])

        self.registry.quarantine("storage.catalog", "repeated health-check failure")

        self.assertEqual(self.registry.get_module("storage.catalog").state, ModuleState.QUARANTINED)
        self.assertEqual(self.registry.get_module("documents.index").state, ModuleState.UNAVAILABLE)
        self.assertEqual(self.registry.available_capabilities(), [])

        self.registry.clear_quarantine("storage.catalog")
        self.assertEqual(self.registry.get_module("storage.catalog").state, ModuleState.ENABLED)

    def test_missing_dependency_is_explained(self) -> None:
        path = self.write_manifest(
            manifest_payload("test.consumer", dependencies=["test.missing"])
        )

        self.registry.sync([path])

        module = self.registry.get_module("test.consumer")
        self.assertEqual(module.state, ModuleState.UNAVAILABLE)
        self.assertEqual(module.state_reason, "missing_dependency:test.missing")

    def test_dependency_cycle_disables_every_cycle_member(self) -> None:
        first = self.write_manifest(
            manifest_payload("cycle.first", dependencies=["cycle.second"])
        )
        second = self.write_manifest(
            manifest_payload("cycle.second", dependencies=["cycle.first"])
        )

        self.registry.sync([first, second])

        self.assertEqual(self.registry.get_module("cycle.first").state_reason, "dependency_cycle")
        self.assertEqual(self.registry.get_module("cycle.second").state_reason, "dependency_cycle")

    def test_default_disabled_module_stays_installed_until_user_enables_it(self) -> None:
        path = self.write_manifest(
            manifest_payload("test.optional", default_enabled=False)
        )
        self.registry.sync([path])

        self.assertEqual(self.registry.get_module("test.optional").state, ModuleState.INSTALLED)

        self.registry.set_enabled("test.optional", True)
        self.assertEqual(self.registry.get_module("test.optional").state, ModuleState.ENABLED)

    def test_updated_default_applies_until_user_explicitly_configures_module(self) -> None:
        path = self.write_manifest(
            manifest_payload("test.default-change", default_enabled=False)
        )
        self.registry.sync([path])
        self.assertEqual(
            self.registry.get_module("test.default-change").state,
            ModuleState.INSTALLED,
        )

        path.write_text(
            json.dumps(manifest_payload("test.default-change", default_enabled=True)),
            encoding="utf-8",
        )
        self.registry.sync([path])
        self.assertEqual(
            self.registry.get_module("test.default-change").state,
            ModuleState.ENABLED,
        )

        self.registry.set_enabled("test.default-change", False)
        self.registry.sync([path])
        self.assertEqual(
            self.registry.get_module("test.default-change").state,
            ModuleState.DISABLED,
        )

    def test_invalid_manifest_update_removes_old_capability(self) -> None:
        path = self.write_manifest(manifest_payload("test.mutable"))
        self.registry.sync([path])
        payload = manifest_payload("test.mutable")
        payload["unexpected"] = True
        path.write_text(json.dumps(payload), encoding="utf-8")

        report = self.registry.sync([path])

        self.assertEqual(len(report.issues), 1)
        self.assertEqual(self.registry.get_module("test.mutable").state, ModuleState.UNAVAILABLE)
        self.assertEqual(self.registry.available_capabilities(), [])


if __name__ == "__main__":
    unittest.main()
