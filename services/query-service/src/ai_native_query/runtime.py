"""Validated adapter between the loopback panel bridge and QueryService."""

from __future__ import annotations

import re
from dataclasses import asdict, is_dataclass
from typing import Callable, Protocol
from uuid import UUID, uuid4

from ai_native_permissions import (
    CapabilityInvocation,
    ExecutionContext,
    ExecutionPhase,
    PermissionGateway,
    TransportContext,
    builtin_policies,
)
from ai_native_storage import PermissionLevel, SortOrder

from .contracts import ContentMatch, DocumentQuery, QueryResult, SearchMode, SearchPage
from .service import QueryService


class IntentPipeline(Protocol):
    def compile_and_plan(self, text: str, *, context: object) -> object: ...


class PlanStore(Protocol):
    def put(self, plan: object) -> None: ...
    def claim(self, plan_id: str) -> object: ...


class PlanExecutor(Protocol):
    def available_capabilities(self) -> tuple[str, ...]: ...
    def execute(
        self, plan: object, *, transport_context: TransportContext | None = None
    ) -> object: ...
    def respond_to_approval(
        self,
        approval_request_id: str,
        *,
        confirmed: bool,
        transport_context: TransportContext | None = None,
    ) -> object: ...


class TaskHistory(Protocol):
    def list_recent(self, *, limit: int = 200) -> tuple[object, ...]: ...
    def get(self, task_id: str, *, include_references: bool = True) -> object: ...
    def request_cancel(self, task_id: str) -> object: ...
    def request_continue(self, task_id: str) -> object: ...


class WorkspaceHistory(Protocol):
    def list_messages(self, *, limit: int = 200) -> tuple[object, ...]: ...
    def list_runs(
        self, *, limit: int = 20, active_only: bool = False
    ) -> tuple[object, ...]: ...
    def run(self, run_id: str) -> object: ...


class WorkspaceController(Protocol):
    def submit(self, text: str, *, transport_context: TransportContext) -> object: ...

    def respond_to_approval(
        self,
        approval_request_id: str,
        *,
        confirmed: bool,
        transport_context: TransportContext,
    ) -> object: ...


class WorkspaceModelController(Protocol):
    def catalog(self, *, offset: int = 0) -> dict[str, object]: ...
    def select(self, name: str) -> dict[str, object]: ...
    def status(self) -> dict[str, object]: ...


class WebController(Protocol):
    def settings(self, payload: dict[str, object]) -> dict[str, object]: ...
    def read(self, payload: dict[str, object], *, transport_context: TransportContext) -> dict[str, object]: ...
    def ask(self, payload: dict[str, object], *, transport_context: TransportContext) -> dict[str, object]: ...


class OcrController(Protocol):
    def settings(self, payload: dict[str, object]) -> dict[str, object]: ...
    def prepare(self, payload: dict[str, object], *, transport_context: TransportContext) -> dict[str, object]: ...
    def start(self, payload: dict[str, object], *, transport_context: TransportContext) -> dict[str, object]: ...
    def status(self, payload: dict[str, object], *, transport_context: TransportContext) -> dict[str, object]: ...
    def cancel(self, payload: dict[str, object], *, transport_context: TransportContext) -> dict[str, object]: ...
    def ask(self, payload: dict[str, object], *, transport_context: TransportContext) -> dict[str, object]: ...


class QueryRuntimeApplication:
    def __init__(
        self,
        query_service: QueryService,
        *,
        scheduler_status: Callable[[], object] | None = None,
        system_monitor_status: Callable[[dict[str, object]], dict[str, object]]
        | None = None,
        system_updates_check: Callable[[dict[str, object]], dict[str, object]]
        | None = None,
        intent_pipeline: IntentPipeline | None = None,
        task_context: Callable[[], object] | None = None,
        plan_store: PlanStore | None = None,
        plan_executor: PlanExecutor | None = None,
        task_ledger: TaskHistory | None = None,
        workspace: WorkspaceHistory | None = None,
        workspace_controller: WorkspaceController | None = None,
        model_catalog: Callable[[], dict[str, object]] | None = None,
        model_decision: Callable[[dict[str, object]], dict[str, object]] | None = None,
        workspace_models: WorkspaceModelController | None = None,
        web_controller: WebController | None = None,
        ocr_controller: OcrController | None = None,
        attachment_controller: object | None = None,
        context_settings: object | None = None,
        ollama_provider_status: Callable[[], dict[str, object]] | None = None,
        ollama_provider_decision: Callable[[dict[str, object]], dict[str, object]]
        | None = None,
        software_snapshot: Callable[[], dict[str, object]] | None = None,
        software_prepare: Callable[[dict[str, object]], dict[str, object]]
        | None = None,
        software_respond: Callable[[dict[str, object]], dict[str, object]]
        | None = None,
        software_control: Callable[[dict[str, object]], dict[str, object]]
        | None = None,
        software_restore: Callable[[dict[str, object]], dict[str, object]]
        | None = None,
        security_snapshot: Callable[[], dict[str, object]] | None = None,
        security_scan: Callable[[dict[str, object]], dict[str, object]] | None = None,
        security_jobs: Callable[[str, dict[str, object]], dict[str, object]] | None = None,
        security_quarantine: Callable[[str, dict[str, object]], dict[str, object]]
        | None = None,
    ) -> None:
        self.query_service = query_service
        self.scheduler_status = scheduler_status
        self.system_monitor_status = system_monitor_status
        self.system_updates_check = system_updates_check
        self.intent_pipeline = intent_pipeline
        self.task_context = task_context
        self.plan_store = plan_store
        self.plan_executor = plan_executor
        self.task_ledger = task_ledger
        self.workspace = workspace
        self.workspace_controller = workspace_controller
        self.model_catalog_callback = model_catalog
        self.model_decision_callback = model_decision
        self.workspace_models = workspace_models
        self.web_controller = web_controller
        self.ocr_controller = ocr_controller
        self.attachment_controller = attachment_controller
        self.context_settings = context_settings
        self.ollama_provider_status_callback = ollama_provider_status
        self.ollama_provider_decision_callback = ollama_provider_decision
        self.software_snapshot_callback = software_snapshot
        self.software_prepare_callback = software_prepare
        self.software_respond_callback = software_respond
        self.software_control_callback = software_control
        self.software_restore_callback = software_restore
        self.security_snapshot_callback = security_snapshot
        self.security_scan_callback = security_scan
        self.security_jobs_callback = security_jobs
        self.security_quarantine_callback = security_quarantine
        if intent_pipeline is not None and task_context is None:
            raise ValueError("task_context is required with intent_pipeline")
        if (plan_store is None) != (plan_executor is None):
            raise ValueError("plan_store and plan_executor must be configured together")

    def capabilities(self) -> list[str]:
        capabilities = [
            "documents.query.search",
            "documents.pdf.extract",
            "storage.collection.snapshot",
            "storage.volumes.read",
            "storage.volumes.enroll",
        ]
        if self.intent_pipeline is not None:
            capabilities.append("intent.compile")
        if self.plan_executor is not None:
            capabilities.append("execution.plan.execute")
            if (
                "storage.materialize.plan-copy"
                in self.plan_executor.available_capabilities()
            ):
                capabilities.append("execution.r1.copy")
        if self.task_ledger is not None:
            capabilities.extend(
                (
                    "tasks.activity.read",
                    "tasks.activity.detail",
                    "tasks.activity.control",
                )
            )
        if self.system_monitor_status is not None:
            capabilities.append("system.monitor.snapshot")
        if self.system_updates_check is not None:
            capabilities.append("system.updates.check")
        if self.workspace is not None:
            capabilities.extend(("workspace.messages.read", "workspace.runs.read"))
        if self.workspace_controller is not None:
            capabilities.extend(("workspace.submit", "workspace.approval.respond"))
        if self.context_settings is not None:
            capabilities.extend(("workspace.context.status", "workspace.context.update", "workspace.context.compress"))
        if self.workspace_models is not None:
            capabilities.extend(("workspace.models.read", "workspace.model.select"))
            if getattr(self.workspace_models, "api_models", None) is not None:
                capabilities.extend(("api.settings", "api.connect", "api.models"))
        if self.web_controller is not None:
            capabilities.extend(("web.settings", "web.page.read", "web.source.ask"))
        if self.ocr_controller is not None:
            capabilities.extend(("ocr.settings", "ocr.prepare", "ocr.start", "ocr.status", "ocr.cancel", "ocr.ask"))
        if self.attachment_controller is not None:
            capabilities.extend(("attachments.prepare", "attachments.status", "attachments.cancel", "attachments.active", "attachments.clear"))
        if self.model_catalog_callback is not None:
            capabilities.append("models.catalog.read")
        if self.model_decision_callback is not None:
            capabilities.append("models.lifecycle.respond")
        if self.ollama_provider_status_callback is not None:
            capabilities.append("providers.ollama.read")
        if self.ollama_provider_decision_callback is not None:
            capabilities.append("providers.ollama.respond")
        if (
            self.model_catalog_callback is not None
            or self.ollama_provider_status_callback is not None
        ):
            capabilities.append("inference.lifecycle.read")
        if self.software_snapshot_callback is not None:
            capabilities.extend(
                (
                    "software.catalog.read",
                    "software.tasks.read",
                    "software.backups.read",
                )
            )
        if self.software_prepare_callback is not None:
            capabilities.extend(("software.install.prepare", "software.remove.prepare"))
        if self.software_respond_callback is not None:
            capabilities.extend(("software.install.commit", "software.remove.commit"))
        if self.software_control_callback is not None:
            capabilities.append("software.tasks.control")
        if self.software_restore_callback is not None:
            capabilities.append("software.backups.restore")
        if self.security_snapshot_callback is not None:
            capabilities.extend(
                (
                    "security.module.status",
                    "security.findings.list",
                    "security.posture.scan",
                )
            )
        if self.security_scan_callback is not None:
            capabilities.extend(("security.files.scan", "security.scan.run"))
        if self.security_jobs_callback is not None:
            capabilities.append("security.scan.jobs")
        if self.security_quarantine_callback is not None:
            capabilities.extend(
                (
                    "security.quarantine.list",
                    "security.quarantine.prepare",
                    "security.quarantine.commit",
                    "security.quarantine.restore",
                )
            )
        return capabilities

    def security_snapshot(
        self, payload: dict[str, object], *, transport_context: TransportContext
    ) -> dict[str, object]:
        if self.security_snapshot_callback is None:
            raise RuntimeError("security_center_unavailable")
        self._require_secure_transport(transport_context)
        if payload:
            raise ValueError("security snapshot does not accept fields")
        result = self.security_snapshot_callback()
        if not isinstance(result, dict):
            raise RuntimeError("security_center_invalid_response")
        return result

    def security_scan(
        self, payload: dict[str, object], *, transport_context: TransportContext
    ) -> dict[str, object]:
        if self.security_scan_callback is None:
            raise RuntimeError("security_center_unavailable")
        self._require_secure_transport(transport_context)
        target = payload.get("target")
        if target in {"quick", "full"}:
            if set(payload) != {"target"}:
                raise ValueError("security scan fields are invalid")
            capability = "security.scan.run"
            arguments = {
                "resource_id": f"{target}-scope",
                "mode": target,
            }
        elif target == "file":
            if set(payload) != {"target", "relative_path"}:
                raise ValueError("security scan fields are invalid")
            relative_path = self._security_relative_path(payload.get("relative_path"))
            capability = "security.files.scan"
            arguments = {"resource_id": "home", "relative_path": relative_path}
        elif target == "folder":
            if set(payload) != {"target", "relative_path", "mode"}:
                raise ValueError("security scan fields are invalid")
            relative_path = self._security_relative_path(payload.get("relative_path"))
            mode = payload.get("mode")
            if mode not in {"quick", "full"}:
                raise ValueError("invalid security scan mode")
            capability = "security.scan.run"
            arguments = {
                "resource_id": "home",
                "relative_path": relative_path,
                "mode": mode,
            }
        else:
            raise ValueError("invalid security scan target")
        self._authorize_security(capability, arguments, transport_context)
        result = self.security_scan_callback(payload)
        if not isinstance(result, dict):
            raise RuntimeError("security_center_invalid_response")
        return result

    def security_job_start(
        self, payload: dict[str, object], *, transport_context: TransportContext
    ) -> dict[str, object]:
        if self.security_jobs_callback is None:
            raise RuntimeError("security_jobs_unavailable")
        self._require_secure_transport(transport_context)
        capability, arguments = self._validate_security_scan(payload)
        self._authorize_security(capability, arguments, transport_context)
        return self._security_job_result("start", payload)

    def security_job_status(
        self, payload: dict[str, object], *, transport_context: TransportContext
    ) -> dict[str, object]:
        self._require_secure_transport(transport_context)
        if not set(payload).issubset({"job_id"}):
            raise ValueError("invalid security job fields")
        return self._security_job_result("status", payload)

    def security_job_cancel(
        self, payload: dict[str, object], *, transport_context: TransportContext
    ) -> dict[str, object]:
        self._require_secure_transport(transport_context)
        if set(payload) != {"job_id"}:
            raise ValueError("invalid security job fields")
        return self._security_job_result("cancel", payload)

    def security_job_history(
        self, payload: dict[str, object], *, transport_context: TransportContext
    ) -> dict[str, object]:
        self._require_secure_transport(transport_context)
        if not set(payload).issubset({"limit"}):
            raise ValueError("invalid security job fields")
        return self._security_job_result("history", payload)

    def security_job_settings(
        self,
        payload: dict[str, object],
        *,
        update: bool,
        transport_context: TransportContext,
    ) -> dict[str, object]:
        self._require_secure_transport(transport_context)
        expected = {"automatic_scans_enabled"} if update else set()
        if set(payload) != expected:
            raise ValueError("invalid security job settings")
        if update and payload["automatic_scans_enabled"] is True:
            self._authorize_security(
                "security.scan.run",
                {"resource_id": "quick-scope", "mode": "quick"},
                transport_context,
            )
        operation = "settings_update" if update else "settings_get"
        return self._security_job_result(operation, payload)

    def _security_job_result(
        self, operation: str, payload: dict[str, object]
    ) -> dict[str, object]:
        if self.security_jobs_callback is None:
            raise RuntimeError("security_jobs_unavailable")
        result = self.security_jobs_callback(operation, payload)
        if not isinstance(result, dict):
            raise RuntimeError("security_center_invalid_response")
        return result

    def security_quarantine_prepare(
        self, payload: dict[str, object], *, transport_context: TransportContext
    ) -> dict[str, object]:
        self._require_secure_transport(transport_context)
        if set(payload) != {"finding_id"}:
            raise ValueError("invalid security quarantine fields")
        finding_id = payload.get("finding_id")
        if type(finding_id) is not int or finding_id < 1:
            raise ValueError("invalid security finding id")
        self._authorize_security_phase(
            "security.quarantine.prepare",
            ExecutionPhase.PREPARE,
            {"finding_id": finding_id},
            transport_context,
            approval_granted=False,
        )
        return self._security_quarantine_result("prepare", payload)

    def security_quarantine_commit(
        self, payload: dict[str, object], *, transport_context: TransportContext
    ) -> dict[str, object]:
        return self._security_quarantine_write(
            "commit", "security.quarantine.commit", payload, transport_context
        )

    def security_quarantine_restore(
        self, payload: dict[str, object], *, transport_context: TransportContext
    ) -> dict[str, object]:
        return self._security_quarantine_write(
            "restore", "security.quarantine.restore", payload, transport_context
        )

    def security_quarantine_cancel(
        self, payload: dict[str, object], *, transport_context: TransportContext
    ) -> dict[str, object]:
        self._require_secure_transport(transport_context)
        if set(payload) != {"quarantine_id"}:
            raise ValueError("invalid security quarantine fields")
        self._security_quarantine_id(payload.get("quarantine_id"))
        return self._security_quarantine_result("cancel", payload)

    def _security_quarantine_write(
        self,
        operation: str,
        capability: str,
        payload: dict[str, object],
        transport_context: TransportContext,
    ) -> dict[str, object]:
        self._require_secure_transport(transport_context)
        if set(payload) != {"quarantine_id", "confirmed"}:
            raise ValueError("invalid security quarantine fields")
        quarantine_id = self._security_quarantine_id(payload.get("quarantine_id"))
        if payload.get("confirmed") is not True:
            raise ValueError("security quarantine confirmation is required")
        arguments = {"quarantine_id": quarantine_id}
        self._authorize_security_phase(
            capability,
            ExecutionPhase.COMMIT,
            arguments,
            transport_context,
            approval_granted=True,
        )
        return self._security_quarantine_result(operation, arguments)

    def _security_quarantine_result(
        self, operation: str, payload: dict[str, object]
    ) -> dict[str, object]:
        if self.security_quarantine_callback is None:
            raise RuntimeError("security_quarantine_unavailable")
        result = self.security_quarantine_callback(operation, payload)
        if not isinstance(result, dict):
            raise RuntimeError("security_center_invalid_response")
        return result

    @staticmethod
    def _security_quarantine_id(value: object) -> str:
        if type(value) is not str:
            raise ValueError("invalid security quarantine id")
        try:
            parsed = UUID(value)
        except (ValueError, AttributeError):
            raise ValueError("invalid security quarantine id") from None
        if str(parsed) != value:
            raise ValueError("invalid security quarantine id")
        return value

    def _validate_security_scan(
        self, payload: dict[str, object]
    ) -> tuple[str, dict[str, object]]:
        target = payload.get("target")
        if target in {"quick", "full"}:
            if set(payload) != {"target"}:
                raise ValueError("security scan fields are invalid")
            return "security.scan.run", {
                "resource_id": f"{target}-scope",
                "mode": target,
            }
        if target == "file":
            if set(payload) != {"target", "relative_path"}:
                raise ValueError("security scan fields are invalid")
            relative_path = self._security_relative_path(payload.get("relative_path"))
            return "security.files.scan", {
                "resource_id": "home",
                "relative_path": relative_path,
            }
        if target == "folder":
            if set(payload) != {"target", "relative_path", "mode"}:
                raise ValueError("security scan fields are invalid")
            relative_path = self._security_relative_path(payload.get("relative_path"))
            mode = payload.get("mode")
            if mode not in {"quick", "full"}:
                raise ValueError("invalid security scan mode")
            return "security.scan.run", {
                "resource_id": "home",
                "relative_path": relative_path,
                "mode": mode,
            }
        raise ValueError("invalid security scan target")

    @staticmethod
    def _security_relative_path(value: object) -> str:
        if (
            type(value) is not str
            or not 1 <= len(value) <= 1024
            or value.startswith(("/", "\\"))
            or "\\" in value
            or any(part in {"", ".", ".."} for part in value.split("/"))
        ):
            raise ValueError("invalid security relative path")
        return value

    @staticmethod
    def _authorize_security(
        capability: str,
        arguments: dict[str, object],
        transport_context: TransportContext,
    ) -> None:
        QueryRuntimeApplication._authorize_security_phase(
            capability,
            ExecutionPhase.EXECUTE,
            arguments,
            transport_context,
            approval_granted=False,
        )

    @staticmethod
    def _authorize_security_phase(
        capability: str,
        phase: ExecutionPhase,
        arguments: dict[str, object],
        transport_context: TransportContext,
        *,
        approval_granted: bool,
    ) -> None:
        gateway = PermissionGateway(
            builtin_policies(), capability_source=lambda: (capability,)
        )
        policy = gateway.policy(capability)
        rule = policy.rule_for(phase)
        if rule is None:
            raise RuntimeError("security_policy_invalid")
        invocation = CapabilityInvocation(
            request_id=str(uuid4()),
            plan_id=str(uuid4()),
            step_id="step_security_scan",
            capability_id=capability,
            phase=phase,
            arguments=arguments,
            declared_risk=policy.risk.value,
            declared_approval_required=policy.plan_approval_required,
            context=ExecutionContext(
                transport_context,
                rule.required_scopes,
                approval_granted,
            ),
        )
        decision = gateway.evaluate(invocation)
        if not decision.allowed:
            raise PermissionError(decision.reason_code)

    def software_snapshot(self, payload: dict[str, object]) -> dict[str, object]:
        if self.software_snapshot_callback is None:
            raise RuntimeError("software_manager_unavailable")
        if payload:
            raise ValueError("software snapshot does not accept fields")
        result = self.software_snapshot_callback()
        if not isinstance(result, dict):
            raise RuntimeError("software_manager_invalid_response")
        return result

    def software_prepare(
        self, payload: dict[str, object], *, transport_context: TransportContext
    ) -> dict[str, object]:
        if self.software_prepare_callback is None:
            raise RuntimeError("software_manager_unavailable")
        self._require_secure_transport(transport_context)
        action = payload.get("action")
        if action == "install":
            expected = {
                "action",
                "application_id",
                "locale",
                "install_location",
                "selected_options",
            }
            capability = "software.install.prepare"
            selected_options = payload.get("selected_options")
            if not isinstance(selected_options, list) or any(
                not isinstance(item, str) for item in selected_options
            ):
                raise ValueError("selected_options must be a string list")
            arguments = {
                "application_id": payload.get("application_id"),
                "locale": payload.get("locale"),
                "install_location": payload.get("install_location"),
                "selected_options": tuple(selected_options),
            }
        elif action == "remove":
            expected = {"action", "application_id", "create_backup"}
            capability = "software.remove.prepare"
            arguments = {
                "application_id": payload.get("application_id"),
                "create_backup": payload.get("create_backup"),
            }
        else:
            raise ValueError("unknown software action")
        if set(payload) != expected:
            raise ValueError("software prepare fields are invalid")
        self._authorize_software(
            capability,
            ExecutionPhase.PREPARE,
            arguments,
            transport_context,
            approval_granted=False,
        )
        result = self.software_prepare_callback(payload)
        if not isinstance(result, dict):
            raise RuntimeError("software_manager_invalid_response")
        return result

    def software_respond(
        self, payload: dict[str, object], *, transport_context: TransportContext
    ) -> dict[str, object]:
        if self.software_respond_callback is None:
            raise RuntimeError("software_manager_unavailable")
        self._require_secure_transport(transport_context)
        if set(payload) != {"task_id", "confirmed", "action", "final_confirmation"}:
            raise ValueError("software confirmation fields are required")
        if not isinstance(payload.get("confirmed"), bool):
            raise ValueError("confirmed must be boolean")
        action = payload.get("action")
        final_confirmation = payload.get("final_confirmation")
        if action not in {"install", "remove"} or not isinstance(
            final_confirmation, bool
        ):
            raise ValueError("software confirmation is invalid")
        if payload["confirmed"]:
            capability = f"software.{action}.commit"
            arguments = {"task_id": payload.get("task_id")}
            if action == "remove":
                arguments["final_confirmation"] = final_confirmation
            self._authorize_software(
                capability,
                ExecutionPhase.COMMIT,
                arguments,
                transport_context,
                approval_granted=True,
            )
        result = self.software_respond_callback(payload)
        if not isinstance(result, dict):
            raise RuntimeError("software_manager_invalid_response")
        return result

    def software_control(
        self, payload: dict[str, object], *, transport_context: TransportContext
    ) -> dict[str, object]:
        if self.software_control_callback is None:
            raise RuntimeError("software_manager_unavailable")
        self._require_secure_transport(transport_context)
        if set(payload) != {"task_id", "action"}:
            raise ValueError("task_id and action are required")
        if payload.get("action") not in {"pause", "resume", "cancel"}:
            raise ValueError("unknown software control action")
        self._authorize_software(
            "software.tasks.control",
            ExecutionPhase.EXECUTE,
            {"task_id": payload.get("task_id"), "action": payload.get("action")},
            transport_context,
            approval_granted=False,
        )
        result = self.software_control_callback(payload)
        if not isinstance(result, dict):
            raise RuntimeError("software_manager_invalid_response")
        return result

    def software_restore(
        self, payload: dict[str, object], *, transport_context: TransportContext
    ) -> dict[str, object]:
        if self.software_restore_callback is None:
            raise RuntimeError("software_manager_unavailable")
        self._require_secure_transport(transport_context)
        if set(payload) != {"backup_id", "confirmed"}:
            raise ValueError("backup_id and confirmation are required")
        backup_id = payload.get("backup_id")
        if not isinstance(backup_id, str) or not backup_id or len(backup_id) > 256:
            raise ValueError("backup_id is invalid")
        if payload.get("confirmed") is not True:
            raise ValueError("restore confirmation is required")
        self._authorize_software(
            "software.backup.restore",
            ExecutionPhase.COMMIT,
            {"backup_id": backup_id},
            transport_context,
            approval_granted=True,
        )
        result = self.software_restore_callback({"backup_id": backup_id})
        if not isinstance(result, dict):
            raise RuntimeError("software_manager_invalid_response")
        return result

    @staticmethod
    def _require_secure_transport(transport_context: TransportContext) -> None:
        if transport_context.transport.value not in {"internal", "unix_peer"}:
            raise PermissionError("secure_transport_required")

    @staticmethod
    def _authorize_software(
        capability: str,
        phase: ExecutionPhase,
        arguments: dict[str, object],
        transport_context: TransportContext,
        *,
        approval_granted: bool,
    ) -> None:
        gateway = PermissionGateway(
            builtin_policies(), capability_source=lambda: (capability,)
        )
        policy = gateway.policy(capability)
        invocation = CapabilityInvocation(
            request_id=str(uuid4()),
            plan_id=str(uuid4()),
            step_id="step_software",
            capability_id=capability,
            phase=phase,
            arguments=arguments,
            declared_risk=policy.risk.value,
            declared_approval_required=policy.plan_approval_required,
            context=ExecutionContext(
                transport_context,
                frozenset({"software.manage"}),
                approval_granted,
            ),
        )
        decision = gateway.evaluate(invocation)
        if not decision.allowed:
            raise PermissionError(decision.reason_code)

    def storage_volumes(self, payload: dict[str, object]) -> dict[str, object]:
        if set(payload) - {"refresh", "available_only"}:
            raise ValueError("unknown storage volume field")
        refresh = payload.get("refresh", False)
        available_only = payload.get("available_only", False)
        if not isinstance(refresh, bool) or not isinstance(available_only, bool):
            raise ValueError("storage volume flags must be booleans")
        volumes = (
            self.query_service.enrollment.discover()
            if refresh
            else self.query_service.enrollment.list(available_only=available_only)
        )
        if refresh and available_only:
            volumes = tuple(volume for volume in volumes if volume.is_available)
        return {"schema_version": 1, "volumes": [asdict(volume) for volume in volumes]}

    def storage_permission(self, payload: dict[str, object]) -> dict[str, object]:
        if set(payload) != {"volume_id", "permission"}:
            raise ValueError("volume_id and permission are required")
        volume_id = self._string(payload, "volume_id")
        try:
            permission = PermissionLevel(self._string(payload, "permission"))
        except ValueError as error:
            raise ValueError("unknown storage permission") from error
        return asdict(
            self.query_service.enrollment.set_permission(volume_id, permission)
        )

    def inference_lifecycle(self, payload: dict[str, object]) -> dict[str, object]:
        if payload:
            raise ValueError("inference lifecycle does not accept fields")
        if self.workspace_models is not None:
            selection = self.workspace_models.status()
            if selection.get("provider") == "api":
                ready = selection["state"] == "ready"
                return {
                    "schema_version": 1, "state": "ready" if ready else "unavailable",
                    "provider": {"provider_id": "api", "display_name": "API", "state": "ready" if ready else "unavailable", "installed": ready, "managed": False, "prompt_required": False},
                    "models": [{"model_id": "workspace.selected", "provider": "api", "provider_model": selection["name"], "display_name": selection.get("display_name", selection["name"]), "role": "workspace_base", "required": True, "state": selection["state"], "effective_state": selection["state"], "installed": ready, "prompt_required": False, "effective_prompt_required": False, "reason": selection.get("reason")}],
                    "errors": [], "active_model": selection["name"],
                    "active_model_display_name": selection.get("display_name", selection["name"]),
                }
        errors: list[dict[str, str]] = []
        try:
            provider = self.ollama_provider_status({})
        except Exception:
            provider = {
                "schema_version": 1,
                "provider_id": "ollama",
                "display_name": "Ollama",
                "state": "error",
                "installed": False,
                "managed": False,
                "version": None,
                "decision": "unset",
                "prompt_required": False,
                "progress_percent": None,
                "completed_bytes": 0,
                "total_bytes": None,
                "reason": "provider_status_unavailable",
            }
            errors.append(
                {"component": "provider.ollama", "code": "status_unavailable"}
            )
        try:
            catalog = self.model_catalog({})
        except Exception:
            catalog = {
                "schema_version": 1,
                "models": [
                    self._unavailable_model(
                        "workspace.qwen",
                        "qwen3.5:2b",
                        "Qwen 3.5 2B",
                        "workspace_base",
                        True,
                    ),
                    self._unavailable_model(
                        "assistant.llama",
                        "llama3.2:3b",
                        "Llama 3.2 3B",
                        "optional_assistant",
                        False,
                    ),
                    self._unavailable_model(
                        "semantic.selector",
                        "qwen3-embedding:0.6b",
                        "Qwen 3 Embedding 0.6B",
                        "semantic_selector",
                        False,
                    ),
                ],
            }
            errors.append({"component": "model.ollama", "code": "catalog_unavailable"})
        models = catalog.get("models")
        if not isinstance(models, list):
            models = []
            errors.append({"component": "model.ollama", "code": "catalog_invalid"})
        valid_models = [value for value in models if isinstance(value, dict)]
        known_ids = {value.get("model_id") for value in valid_models}
        required_models = (
            (
                "workspace.qwen",
                "qwen3.5:2b",
                "Qwen 3.5 2B",
                "workspace_base",
                True,
            ),
            (
                "assistant.llama",
                "llama3.2:3b",
                "Llama 3.2 3B",
                "optional_assistant",
                False,
            ),
            (
                "semantic.selector",
                "qwen3-embedding:0.6b",
                "Qwen 3 Embedding 0.6B",
                "semantic_selector",
                False,
            ),
        )
        for model_id, provider_model, display_name, role, required in required_models:
            if model_id in known_ids:
                continue
            valid_models.append(
                self._unavailable_model(
                    model_id,
                    provider_model,
                    display_name,
                    role,
                    required,
                    reason="model_status_missing",
                )
            )
            errors.append({"component": model_id, "code": "status_missing"})
        # An executable on disk is not an inference provider until its loopback
        # API is reachable. Treating `installed` as ready can bind the model
        # catalog to a different Ollama daemon and model store.
        provider_ready = provider.get("state") == "ready"
        projected: list[dict[str, object]] = []
        for value in valid_models:
            model = dict(value)
            lifecycle_state = model.get("state", "error")
            if provider_ready:
                model["effective_state"] = lifecycle_state
                model["blocked_by"] = None
                model["effective_prompt_required"] = (
                    model.get("prompt_required") is True
                )
            else:
                model["effective_state"] = "blocked"
                model["blocked_by"] = "provider.ollama"
                model["effective_prompt_required"] = False
            projected.append(model)
        overall = self._inference_overall_state(provider, projected, errors)
        active_model = None
        if self.workspace_models is not None:
            selection = self.workspace_models.status()
            active_model = selection["name"]
            for model in projected:
                if (
                    model.get("role") == "workspace_base"
                    and model.get("provider_model") != active_model
                ):
                    model.update(
                        required=False, state="unused", effective_state="unused",
                        prompt_required=False, effective_prompt_required=False,
                    )
            selected = next(
                (item for item in projected if item.get("provider_model") == active_model),
                None,
            )
            if selected is None:
                selected = self._unavailable_model(
                    "workspace.selected", active_model, active_model, "workspace_base", True
                )
                projected.append(selected)
            selected.update(
                required=True, state=selection["state"],
                effective_state=selection["state"] if provider_ready else "blocked",
                installed=selection.get("installed", False),
                reason=selection.get("reason"),
            )
            selected["blocked_by"] = None if provider_ready else "provider.ollama"
            if selection["state"] == "ready":
                selected.update(prompt_required=False, effective_prompt_required=False)
            overall = self._inference_overall_state(provider, projected, errors)
        result = {
            "schema_version": 1,
            "state": overall,
            "provider": provider,
            "models": projected,
            "errors": errors,
        }
        if active_model is not None:
            result["active_model"] = active_model
        return result

    def ocr_operation(self, operation: str, payload: dict[str, object], *, transport_context: TransportContext) -> dict[str, object]:
        if self.ocr_controller is None:
            raise RuntimeError("ocr_unavailable")
        if operation == "settings":
            return self.ocr_controller.settings(payload)
        if operation not in {"prepare", "start", "status", "cancel", "ask"}:
            raise ValueError("unknown OCR operation")
        return getattr(self.ocr_controller, operation)(payload, transport_context=transport_context)

    def context_operation(self, operation: str, payload: dict[str, object]) -> dict[str, object]:
        if self.context_settings is None:
            raise RuntimeError("context_settings_unavailable")
        if operation == "status" and not payload:
            return self.context_settings.status()
        if operation == "update":
            return self.context_settings.configure(payload)
        if operation == "compress" and not payload:
            self.workspace_controller.compress_context()
            return self.context_settings.status()
        raise ValueError("invalid context operation")

    def attachment_operation(self, operation: str, payload: dict[str, object], *, transport_context: TransportContext) -> dict[str, object]:
        if self.attachment_controller is None:
            raise RuntimeError("attachments_unavailable")
        if operation not in {"prepare", "status", "cancel", "active", "clear"}:
            raise ValueError("unknown attachment operation")
        return getattr(self.attachment_controller, operation)(payload, transport_context=transport_context)

    def web_operation(self, operation: str, payload: dict[str, object], *, transport_context: TransportContext) -> dict[str, object]:
        if self.web_controller is None:
            raise RuntimeError("web_unavailable")
        if operation == "settings":
            return self.web_controller.settings(payload)
        if operation == "read":
            return self.web_controller.read(payload, transport_context=transport_context)
        if operation == "ask":
            return self.web_controller.ask(payload, transport_context=transport_context)
        raise ValueError("unknown web operation")

    def workspace_model_catalog(self, payload: dict[str, object]) -> dict[str, object]:
        if set(payload) - {"offset"} or type(payload.get("offset", 0)) is not int or payload.get("offset", 0) < 0:
            raise ValueError("invalid catalog offset")
        if self.workspace_models is None:
            raise RuntimeError("workspace_models_unavailable")
        if payload:
            return self.workspace_models.catalog(offset=payload["offset"])
        return self.workspace_models.catalog()

    def api_model_operation(self, operation: str, payload: dict[str, object]) -> dict[str, object]:
        controller = getattr(self.workspace_models, "api_models", None)
        if controller is None:
            raise RuntimeError("api_models_unavailable")
        if operation not in {"settings", "connect", "models"}:
            raise ValueError("unknown API operation")
        return getattr(controller, operation)(payload)

    def select_workspace_model(self, payload: dict[str, object]) -> dict[str, object]:
        if set(payload) != {"name"}:
            raise ValueError("exactly name is required")
        name = self._string(payload, "name")
        if self.workspace_models is None:
            raise RuntimeError("workspace_models_unavailable")
        return self.workspace_models.select(name)

    def ollama_provider_status(self, payload: dict[str, object]) -> dict[str, object]:
        if self.ollama_provider_status_callback is None:
            raise RuntimeError("ollama_provider_unavailable")
        if payload:
            raise ValueError("provider status does not accept fields")
        result = self.ollama_provider_status_callback()
        if not isinstance(result, dict):
            raise RuntimeError("ollama_provider_invalid_response")
        return result

    def respond_to_ollama_provider(
        self, payload: dict[str, object]
    ) -> dict[str, object]:
        if self.ollama_provider_decision_callback is None:
            raise RuntimeError("ollama_provider_unavailable")
        if set(payload) != {"decision"}:
            raise ValueError("exactly decision is required")
        decision = self._string(payload, "decision")
        if decision not in {"install", "later", "never"}:
            raise ValueError("unknown provider decision")
        result = self.ollama_provider_decision_callback({"decision": decision})
        if not isinstance(result, dict):
            raise RuntimeError("ollama_provider_invalid_response")
        return result

    @staticmethod
    def _unavailable_model(
        model_id: str,
        provider_model: str,
        display_name: str,
        role: str,
        required: bool,
        *,
        reason: str = "model_catalog_unavailable",
    ) -> dict[str, object]:
        return {
            "model_id": model_id,
            "provider": "ollama",
            "provider_model": provider_model,
            "display_name": display_name,
            "role": role,
            "required": required,
            "installed": False,
            "decision": "unset",
            "prompt_required": False,
            "state": "error",
            "progress_percent": None,
            "completed_bytes": 0,
            "total_bytes": None,
            "reason": reason,
        }

    @staticmethod
    def _inference_overall_state(
        provider: dict[str, object],
        models: list[dict[str, object]],
        errors: list[dict[str, str]],
    ) -> str:
        if errors or provider.get("state") in {"error", "unsupported"}:
            return "error"
        provider_state = provider.get("state")
        if provider_state in {"starting", "downloading", "installing"}:
            return "provider_preparing"
        if provider_state != "ready":
            return (
                "action_required"
                if provider.get("prompt_required") is True
                else "blocked"
            )
        states = {model.get("state") for model in models}
        if states & {"error", "unavailable"}:
            return "error"
        if states & {"starting", "downloading"}:
            return "models_preparing"
        if any(model.get("prompt_required") is True for model in models):
            return "action_required"
        required = [model for model in models if model.get("required") is True]
        return (
            "ready"
            if required and all(model.get("state") == "ready" for model in required)
            else "blocked"
        )

    def model_catalog(self, payload: dict[str, object]) -> dict[str, object]:
        if self.model_catalog_callback is None:
            raise RuntimeError("model_catalog_unavailable")
        if payload:
            raise ValueError("model catalog does not accept fields")
        result = self.model_catalog_callback()
        if not isinstance(result, dict):
            raise RuntimeError("model_catalog_invalid_response")
        return result

    def respond_to_model(self, payload: dict[str, object]) -> dict[str, object]:
        if self.model_decision_callback is None:
            raise RuntimeError("model_lifecycle_unavailable")
        if set(payload) != {"model_id", "decision"}:
            raise ValueError("model_id and decision are required")
        model_id = self._string(payload, "model_id")
        decision = self._string(payload, "decision")
        if re.fullmatch(r"[a-z][a-z0-9]*(?:[._-][a-z0-9]+){1,7}", model_id) is None:
            raise ValueError("unknown model_id")
        catalog = self.model_catalog({})
        models = catalog.get("models")
        if not isinstance(models, list) or model_id not in {
            item.get("model_id") for item in models if isinstance(item, dict)
        }:
            raise ValueError("unknown model_id")
        if decision not in {"download", "later", "never"}:
            raise ValueError("unknown model decision")
        result = self.model_decision_callback(
            {"model_id": model_id, "decision": decision}
        )
        if not isinstance(result, dict):
            raise RuntimeError("model_lifecycle_invalid_response")
        return result

    def workspace_submit(
        self,
        payload: dict[str, object],
        *,
        transport_context: TransportContext,
    ) -> object:
        if self.workspace_controller is None:
            raise RuntimeError("workspace_controller_unavailable")
        if "text" not in payload or set(payload) - {"text", "attachments"}:
            raise ValueError("text and optional attachments are required")
        text = self._string(payload, "text")
        if not text.strip() or len(text) > 4_000:
            raise ValueError("workspace text must contain from 1 to 4000 characters")
        if "attachments" not in payload:
            return self.workspace_controller.submit(
                text, transport_context=transport_context
            )
        from ai_native_workspace import WorkspaceAttachment

        entries = payload["attachments"]
        if not isinstance(entries, list) or len(entries) > 8:
            raise ValueError("attachments must be a bounded list")
        if len(entries) == 1 and isinstance(entries[0], dict) and set(entries[0]) == {"source_id"}:
            source_id = entries[0]["source_id"]
            try:
                if not isinstance(source_id, str) or str(UUID(source_id)) != source_id:
                    raise ValueError("invalid source_id")
            except (ValueError, AttributeError):
                raise ValueError("invalid source_id") from None
            if self.attachment_controller is None:
                raise RuntimeError("attachments_unavailable")
            source = self.attachment_controller.resolve(source_id, transport_context=transport_context)
            run = self.workspace_controller.submit(
                text, transport_context=transport_context,
                attachments=(WorkspaceAttachment("document", source.source_name[:200], source_id),),
            )
            # The run is already accepted. Expiry or removal in this narrow
            # window must not turn an accepted submission into an HTTP failure.
            try:
                self.attachment_controller.set_active(source_id, transport_context=transport_context)
            except RuntimeError:
                pass
            return run
        if any(
            not isinstance(item, dict) or set(item) != {"kind", "name"}
            for item in entries
        ):
            raise ValueError("attachment metadata must contain kind and name only")
        return self.workspace_controller.submit(
            text,
            transport_context=transport_context,
            attachments=tuple(WorkspaceAttachment(**item) for item in entries),
        )

    def workspace_approval(
        self,
        payload: dict[str, object],
        *,
        transport_context: TransportContext,
    ) -> object:
        if self.workspace_controller is None:
            raise RuntimeError("workspace_controller_unavailable")
        if set(payload) != {"approval_request_id", "confirmed"}:
            raise ValueError("approval_request_id and confirmed are required")
        confirmed = payload.get("confirmed")
        if not isinstance(confirmed, bool):
            raise ValueError("confirmed must be a boolean")
        return self.workspace_controller.respond_to_approval(
            self._string(payload, "approval_request_id"),
            confirmed=confirmed,
            transport_context=transport_context,
        )

    def workspace_messages(self, payload: dict[str, object]) -> tuple[object, ...]:
        if self.workspace is None:
            raise RuntimeError("workspace_unavailable")
        if set(payload) - {"limit"}:
            raise ValueError("unknown workspace message field")
        limit = payload.get("limit", 200)
        if (
            isinstance(limit, bool)
            or not isinstance(limit, int)
            or not 1 <= limit <= 500
        ):
            raise ValueError("workspace message limit must be from 1 to 500")
        return self.workspace.list_messages(limit=limit)

    def workspace_run(self, payload: dict[str, object]) -> object:
        if self.workspace is None:
            raise RuntimeError("workspace_unavailable")
        if set(payload) != {"run_id"}:
            raise ValueError("exactly run_id is required")
        return self.workspace.run(self._string(payload, "run_id"))

    def workspace_runs(self, payload: dict[str, object]) -> tuple[object, ...]:
        if self.workspace is None:
            raise RuntimeError("workspace_unavailable")
        if set(payload) - {"limit", "active_only"}:
            raise ValueError("unknown workspace runs field")
        limit = payload.get("limit", 20)
        active_only = payload.get("active_only", False)
        if (
            isinstance(limit, bool)
            or not isinstance(limit, int)
            or not 1 <= limit <= 100
        ):
            raise ValueError("workspace runs limit must be from 1 to 100")
        if not isinstance(active_only, bool):
            raise ValueError("active_only must be a boolean")
        return self.workspace.list_runs(limit=limit, active_only=active_only)

    def check_system_updates(self, payload: dict[str, object]) -> dict[str, object]:
        if self.system_updates_check is None:
            raise RuntimeError("system_updates_unavailable")
        if payload:
            raise ValueError("system update check does not accept fields")
        result = self.system_updates_check(payload)
        if not isinstance(result, dict):
            raise RuntimeError("system_updates_invalid_response")
        return result

    def system_status(
        self, payload: dict[str, object] | None = None
    ) -> dict[str, object]:
        if self.system_monitor_status is None:
            raise RuntimeError("system_monitor_unavailable")
        request = payload or {}
        if not isinstance(request, dict):
            raise ValueError("system monitor request must be an object")
        if set(request) - {"process_limit", "process_sort", "process_order"}:
            raise ValueError("unknown system monitor request field")
        process_limit = request.get("process_limit", 20)
        if (
            isinstance(process_limit, bool)
            or not isinstance(process_limit, int)
            or not 1 <= process_limit <= 50
        ):
            raise ValueError("process_limit must be an integer from 1 to 50")
        if request.get("process_sort", "cpu") not in {"cpu", "memory"}:
            raise ValueError("process_sort must be cpu or memory")
        if request.get("process_order", "desc") not in {"asc", "desc"}:
            raise ValueError("process_order must be asc or desc")
        status = self.system_monitor_status(request)
        if not isinstance(status, dict):
            raise RuntimeError("system_monitor_invalid_response")
        return status

    def tasks(self) -> tuple[object, ...]:
        if self.task_ledger is None:
            raise RuntimeError("task_ledger_unavailable")
        # Keep the single-frame Unix response comfortably below 64 KiB.
        # The panel currently renders only the first ten records.
        return self.task_ledger.list_recent(limit=50)

    def task_detail(self, payload: dict[str, object]) -> object:
        if self.task_ledger is None:
            raise RuntimeError("task_ledger_unavailable")
        self._only_task_id(payload)
        return self.task_ledger.get(self._string(payload, "task_id"))

    def cancel_task(self, payload: dict[str, object]) -> object:
        if self.task_ledger is None:
            raise RuntimeError("task_ledger_unavailable")
        self._only_task_id(payload)
        return self.task_ledger.request_cancel(self._string(payload, "task_id"))

    def continue_task(self, payload: dict[str, object]) -> object:
        if self.task_ledger is None:
            raise RuntimeError("task_ledger_unavailable")
        self._only_task_id(payload)
        return self.task_ledger.request_continue(self._string(payload, "task_id"))

    def search(self, payload: dict[str, object]) -> list[QueryResult]:
        return self.query_service.search(self._document_query(payload))

    def search_page(self, payload: dict[str, object]) -> SearchPage:
        return self.query_service.search_page(self._document_query(payload))

    def _document_query(self, payload: dict[str, object]) -> DocumentQuery:
        unknown = set(payload) - {
            "text",
            "content_match",
            "mode",
            "name_contains",
            "extensions",
            "volume_ids",
            "sort_by",
            "limit",
            "offset",
        }
        if unknown:
            raise ValueError(f"unknown search fields: {sorted(unknown)}")
        text = self._string(payload, "text")
        raw_content_match = payload.get("content_match")
        content_match = None
        if raw_content_match is not None:
            if not isinstance(raw_content_match, str):
                raise ValueError("content_match must be a string")
            try:
                content_match = ContentMatch(raw_content_match)
            except ValueError as error:
                raise ValueError("unsupported content match") from error
        if bool(text) and content_match is None:
            raise ValueError("content_match is required for content search")
        if not text and content_match is not None:
            raise ValueError("content_match requires non-empty text")
        raw_mode = payload.get("mode", "content" if text else "metadata")
        if not isinstance(raw_mode, str):
            raise ValueError("mode must be a string")
        try:
            mode = SearchMode(raw_mode)
        except ValueError as error:
            raise ValueError("unsupported search mode") from error
        name_contains = self._strings(payload, "name_contains")
        extensions = self._strings(payload, "extensions")
        volume_ids = self._strings(payload, "volume_ids")
        raw_sort_by = payload.get("sort_by", SortOrder.NAME_ASC.value)
        if not isinstance(raw_sort_by, str):
            raise ValueError("sort_by must be a string")
        try:
            sort_by = SortOrder(raw_sort_by)
        except ValueError as error:
            raise ValueError("unsupported sort order") from error
        limit = payload.get("limit", 20)
        if isinstance(limit, bool) or not isinstance(limit, int):
            raise ValueError("limit must be an integer")
        offset = payload.get("offset", 0)
        if isinstance(offset, bool) or not isinstance(offset, int):
            raise ValueError("offset must be an integer")
        return DocumentQuery(
            mode=mode,
            text=text,
            content_match=content_match,
            name_contains=name_contains,
            extensions=extensions,
            volume_ids=volume_ids,
            sort_by=sort_by,
            limit=limit,
            offset=offset,
        )

    def index_status(self) -> dict[str, object]:
        status: dict[str, object] = {
            "catalog": self.query_service.catalog.status(),
            "content_index": self.query_service.indexer.get_index_status(),
        }
        if self.scheduler_status is not None:
            scheduler = self.scheduler_status()
            status["scheduler"] = (
                asdict(scheduler) if is_dataclass(scheduler) else scheduler
            )
        return status

    def compile_intent(self, payload: dict[str, object]) -> object:
        if self.intent_pipeline is None:
            raise RuntimeError("intent_compiler_unavailable")
        unknown = set(payload) - {"text"}
        if unknown:
            raise ValueError(f"unknown fields: {sorted(unknown)}")
        text = self._string(payload, "text")
        if not text.strip():
            raise ValueError("text is required")
        if self.task_context is None:
            raise RuntimeError("intent_context_unavailable")
        result = self.intent_pipeline.compile_and_plan(
            text, context=self.task_context()
        )
        plan = getattr(result, "plan", None)
        if plan is not None and self.plan_store is not None:
            self.plan_store.put(plan)
        return result

    def execute_plan(
        self,
        payload: dict[str, object],
        *,
        transport_context: TransportContext | None = None,
    ) -> object:
        if self.plan_store is None or self.plan_executor is None:
            raise RuntimeError("execution_orchestrator_unavailable")
        unknown = set(payload) - {"plan_id"}
        if unknown:
            raise ValueError(f"unknown fields: {sorted(unknown)}")
        plan_id = self._string(payload, "plan_id")
        plan = self.plan_store.claim(plan_id)
        return self.plan_executor.execute(plan, transport_context=transport_context)

    def respond_to_approval(
        self,
        payload: dict[str, object],
        *,
        transport_context: TransportContext | None = None,
    ) -> object:
        if self.plan_executor is None:
            raise RuntimeError("execution_orchestrator_unavailable")
        unknown = set(payload) - {"approval_request_id", "confirmed"}
        if unknown:
            raise ValueError(f"unknown fields: {sorted(unknown)}")
        request_id = self._string(payload, "approval_request_id")
        confirmed = payload.get("confirmed")
        if not isinstance(confirmed, bool):
            raise ValueError("confirmed must be a boolean")
        return self.plan_executor.respond_to_approval(
            request_id,
            confirmed=confirmed,
            transport_context=transport_context,
        )

    @staticmethod
    def _only_task_id(payload: dict[str, object]) -> None:
        if set(payload) != {"task_id"}:
            raise ValueError("exactly task_id is required")

    @staticmethod
    def _string(payload: dict[str, object], key: str) -> str:
        value = payload.get(key, "")
        if not isinstance(value, str):
            raise ValueError(f"{key} must be a string")
        if len(value) > 2_000:
            raise ValueError(f"{key} is too long")
        return value

    @staticmethod
    def _strings(payload: dict[str, object], key: str) -> tuple[str, ...]:
        value = payload.get(key, ())
        if not isinstance(value, (list, tuple)) or any(
            not isinstance(item, str) for item in value
        ):
            raise ValueError(f"{key} must be a list of strings")
        if len(value) > 100:
            raise ValueError(f"{key} has too many values")
        return tuple(value)
