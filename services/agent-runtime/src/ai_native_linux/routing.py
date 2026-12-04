"""Transport-neutral routing and redacted runtime error envelopes."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Protocol
from uuid import uuid4

from ai_native_intents import ContextWindowExceededError
from ai_native_ledger import InvalidTransitionError, TaskNotFoundError
from ai_native_permissions import TransportContext


class RuntimeApplication(Protocol):
    def capabilities(self) -> list[str]: ...
    def search(self, payload: dict[str, object]) -> list[object]: ...
    def search_page(self, payload: dict[str, object]) -> object: ...
    def index_status(self) -> dict[str, object]: ...
    def system_status(
        self, payload: dict[str, object] | None = None
    ) -> dict[str, object]: ...
    def check_system_updates(self, payload: dict[str, object]) -> dict[str, object]: ...
    def compile_intent(self, payload: dict[str, object]) -> object: ...
    def execute_plan(
        self, payload: dict[str, object], *, transport_context: TransportContext
    ) -> object: ...
    def respond_to_approval(
        self, payload: dict[str, object], *, transport_context: TransportContext
    ) -> object: ...
    def tasks(self) -> tuple[object, ...]: ...
    def task_detail(self, payload: dict[str, object]) -> object: ...
    def cancel_task(self, payload: dict[str, object]) -> object: ...
    def continue_task(self, payload: dict[str, object]) -> object: ...
    def workspace_messages(self, payload: dict[str, object]) -> tuple[object, ...]: ...
    def workspace_runs(self, payload: dict[str, object]) -> tuple[object, ...]: ...
    def workspace_run(self, payload: dict[str, object]) -> object: ...
    def workspace_submit(
        self, payload: dict[str, object], *, transport_context: TransportContext
    ) -> object: ...
    def workspace_approval(
        self, payload: dict[str, object], *, transport_context: TransportContext
    ) -> object: ...
    def model_catalog(self, payload: dict[str, object]) -> dict[str, object]: ...
    def respond_to_model(self, payload: dict[str, object]) -> dict[str, object]: ...
    def ollama_provider_status(self, payload: dict[str, object]) -> dict[str, object]: ...
    def respond_to_ollama_provider(
        self, payload: dict[str, object]
    ) -> dict[str, object]: ...
    def inference_lifecycle(self, payload: dict[str, object]) -> dict[str, object]: ...
    def workspace_model_catalog(self, payload: dict[str, object]) -> dict[str, object]: ...
    def select_workspace_model(self, payload: dict[str, object]) -> dict[str, object]: ...
    def api_model_operation(self, operation: str, payload: dict[str, object]) -> dict[str, object]: ...
    def web_operation(self, operation: str, payload: dict[str, object], *, transport_context: TransportContext) -> dict[str, object]: ...
    def ocr_operation(self, operation: str, payload: dict[str, object], *, transport_context: TransportContext) -> dict[str, object]: ...
    def attachment_operation(self, operation: str, payload: dict[str, object], *, transport_context: TransportContext) -> dict[str, object]: ...
    def context_operation(self, operation: str, payload: dict[str, object]) -> dict[str, object]: ...
    def storage_volumes(self, payload: dict[str, object]) -> dict[str, object]: ...
    def storage_permission(self, payload: dict[str, object]) -> dict[str, object]: ...
    def software_snapshot(self, payload: dict[str, object]) -> dict[str, object]: ...
    def software_prepare(
        self, payload: dict[str, object], *, transport_context: TransportContext
    ) -> dict[str, object]: ...
    def software_respond(
        self, payload: dict[str, object], *, transport_context: TransportContext
    ) -> dict[str, object]: ...
    def software_control(
        self, payload: dict[str, object], *, transport_context: TransportContext
    ) -> dict[str, object]: ...
    def software_restore(
        self, payload: dict[str, object], *, transport_context: TransportContext
    ) -> dict[str, object]: ...
    def security_snapshot(
        self, payload: dict[str, object], *, transport_context: TransportContext
    ) -> dict[str, object]: ...
    def security_scan(
        self, payload: dict[str, object], *, transport_context: TransportContext
    ) -> dict[str, object]: ...
    def security_quarantine_prepare(
        self, payload: dict[str, object], *, transport_context: TransportContext
    ) -> dict[str, object]: ...
    def security_quarantine_commit(
        self, payload: dict[str, object], *, transport_context: TransportContext
    ) -> dict[str, object]: ...
    def security_quarantine_restore(
        self, payload: dict[str, object], *, transport_context: TransportContext
    ) -> dict[str, object]: ...
    def security_quarantine_cancel(
        self, payload: dict[str, object], *, transport_context: TransportContext
    ) -> dict[str, object]: ...


@dataclass(frozen=True)
class RuntimeResponse:
    status: int
    payload: object


class RuntimeRouter:
    def __init__(
        self,
        application: RuntimeApplication,
        *,
        transport_context: TransportContext | None = None,
        allow_r1: bool = True,
    ) -> None:
        self.application = application
        self.transport_context = transport_context or TransportContext.internal()
        self.allow_r1 = allow_r1

    def dispatch(
        self,
        method: str,
        path: str,
        payload: dict[str, object] | None = None,
        *,
        request_id: str | None = None,
        transport_context: TransportContext | None = None,
    ) -> RuntimeResponse:
        correlation_id = request_id or str(uuid4())
        try:
            if method == "GET":
                return self._get(path, correlation_id)
            if method == "POST":
                if payload is None:
                    raise ValueError("request_body_required")
                return self._post(
                    path,
                    payload,
                    correlation_id,
                    transport_context or self.transport_context,
                )
            return self.error(405, "method_not_allowed", False, correlation_id)
        except TaskNotFoundError:
            return self.error(404, "task_not_found", False, correlation_id)
        except InvalidTransitionError:
            return self.error(409, "task_action_not_available", False, correlation_id)
        except ContextWindowExceededError:
            return self.error(409, "context_window_exceeded", False, correlation_id)
        except RuntimeError:
            return self.error(503, "service_unavailable", True, correlation_id)
        except PermissionError:
            return self.error(403, "permission_denied", False, correlation_id)
        except (ValueError, KeyError):
            return self.error(400, "invalid_request", False, correlation_id)
        except Exception:
            return self.error(500, "internal_error", True, correlation_id)

    def _get(self, path: str, request_id: str) -> RuntimeResponse:
        if path == "/v1/health":
            return RuntimeResponse(200, {"status": "ok"})
        if path == "/v1/capabilities":
            capabilities = self.application.capabilities()
            if not self.allow_r1:
                restricted = {
                    "execution.r1.copy",
                    "tasks.activity.detail",
                    "tasks.activity.control",
                    "workspace.messages.read",
                    "workspace.runs.read",
                    "workspace.submit",
                    "workspace.approval.respond",
                    "models.catalog.read",
                    "models.lifecycle.respond",
                    "providers.ollama.read",
                    "providers.ollama.respond",
                    "inference.lifecycle.read",
                    "storage.volumes.read",
                    "storage.volumes.enroll",
                    "software.catalog.read",
                    "software.tasks.read",
                    "software.backups.read",
                    "software.install.prepare",
                    "software.install.commit",
                    "software.remove.prepare",
                    "software.remove.commit",
                    "software.tasks.control",
                    "software.backups.restore",
                    "security.module.status",
                    "security.findings.list",
                    "security.posture.scan",
                    "security.files.scan",
                    "security.scan.run",
                    "api.settings",
                    "api.connect",
                    "api.models",
                    "attachments.prepare",
                    "attachments.status",
                    "attachments.cancel",
                    "workspace.context.status",
                    "workspace.context.update",
                    "workspace.context.compress",
                    "attachments.active",
                    "attachments.clear",
                }
                capabilities = [item for item in capabilities if item not in restricted]
            return RuntimeResponse(200, {"capabilities": capabilities})
        if path == "/v1/index-status":
            return RuntimeResponse(200, self.application.index_status())
        if path == "/v1/system-status":
            return RuntimeResponse(200, self.application.system_status())
        if path == "/v1/tasks":
            return RuntimeResponse(
                200, {"tasks": [asdict(item) for item in self.application.tasks()]}
            )
        return self.error(404, "not_found", False, request_id)

    def _post(
        self,
        path: str,
        payload: dict[str, object],
        request_id: str,
        transport_context: TransportContext,
    ) -> RuntimeResponse:
        if path == "/v1/search":
            return RuntimeResponse(
                200, {"results": [asdict(item) for item in self.application.search(payload)]}
            )
        if path == "/v1/search-page":
            return RuntimeResponse(200, asdict(self.application.search_page(payload)))
        if path in {"/v1/storage/volumes", "/v1/storage/permission"}:
            if not self.allow_r1:
                return self.error(403, "secure_transport_required", False, request_id)
            operation = (
                self.application.storage_volumes
                if path == "/v1/storage/volumes"
                else self.application.storage_permission
            )
            return RuntimeResponse(200, operation(payload))
        if path == "/v1/system-status":
            return RuntimeResponse(200, self.application.system_status(payload))
        if path == "/v1/system-updates/check":
            return RuntimeResponse(200, self.application.check_system_updates(payload))
        if path in {"/v1/workspace/context/status", "/v1/workspace/context/update", "/v1/workspace/context/compress"}:
            if not self.allow_r1:
                return self.error(403, "secure_transport_required", False, request_id)
            from ai_native_workspace import WorkspaceBusyError

            from .context_settings import ContextSettingsError

            try:
                return RuntimeResponse(202 if path.endswith("/compress") else 200, self.application.context_operation(
                    path.rsplit("/", 1)[1], payload,
                ))
            except ContextSettingsError as error:
                return self.error(error.status, error.code, False, request_id)
            except WorkspaceBusyError:
                return self.error(409, "workspace_model_busy", True, request_id)
        if path in {"/v1/api/settings", "/v1/api/connect", "/v1/api/models"}:
            if not self.allow_r1:
                return self.error(403, "secure_transport_required", False, request_id)
            from ai_native_workspace import WorkspaceBusyError

            from .api_models import ApiModelsError
            try:
                return RuntimeResponse(200, self.application.api_model_operation(path.rsplit("/", 1)[1], payload))
            except ApiModelsError as error:
                return self.error(error.status, error.code, error.status >= 500, request_id)
            except WorkspaceBusyError:
                return self.error(409, "workspace_model_busy", True, request_id)
        if path in {"/v1/attachments/prepare", "/v1/attachments/status", "/v1/attachments/cancel", "/v1/attachments/active", "/v1/attachments/clear"}:
            if not self.allow_r1:
                return self.error(403, "secure_transport_required", False, request_id)
            from .ocr import OcrOperationError
            try:
                return RuntimeResponse(200, self.application.attachment_operation(
                    path.rsplit("/", 1)[1], payload, transport_context=transport_context,
                ))
            except OcrOperationError as error:
                return self.error(error.status, error.code, error.retryable, request_id)
        if path in {"/v1/ocr/settings", "/v1/ocr/prepare", "/v1/ocr/start", "/v1/ocr/status", "/v1/ocr/cancel", "/v1/ocr/ask"}:
            if not self.allow_r1:
                return self.error(403, "secure_transport_required", False, request_id)
            from ai_native_workspace import WorkspaceBusyError

            from .ocr import OcrOperationError
            try:
                return RuntimeResponse(200, self.application.ocr_operation(
                    path.rsplit("/", 1)[1], payload, transport_context=transport_context,
                ))
            except OcrOperationError as error:
                return self.error(error.status, error.code, error.retryable, request_id)
            except WorkspaceBusyError:
                return self.error(409, "workspace_model_busy", True, request_id)
        if path in {"/v1/web/settings", "/v1/web/read", "/v1/web/ask"}:
            if not self.allow_r1:
                return self.error(403, "secure_transport_required", False, request_id)
            from ai_native_workspace import WorkspaceBusyError

            from .web import WebOperationError
            try:
                return RuntimeResponse(200, self.application.web_operation(
                    path.rsplit("/", 1)[1], payload, transport_context=transport_context,
                ))
            except WebOperationError as error:
                return self.error(error.status, error.code, error.retryable, request_id)
            except WorkspaceBusyError:
                return self.error(409, "workspace_model_busy", True, request_id)
        if path in {"/v1/workspace/models", "/v1/workspace/model/select"}:
            if not self.allow_r1:
                return self.error(403, "secure_transport_required", False, request_id)
            from ai_native_workspace import WorkspaceBusyError

            from .api_models import ApiModelsError

            operation = (
                self.application.workspace_model_catalog
                if path == "/v1/workspace/models"
                else self.application.select_workspace_model
            )
            try:
                return RuntimeResponse(200, operation(payload))
            except WorkspaceBusyError:
                return self.error(409, "workspace_model_busy", True, request_id)
            except ApiModelsError as error:
                return self.error(error.status, error.code, error.status >= 500, request_id)
            except ValueError:
                return self.error(400, "model_not_available", False, request_id)
        if path in {"/v1/models/catalog", "/v1/models/respond"}:
            if not self.allow_r1:
                return self.error(403, "secure_transport_required", False, request_id)
            operation = (
                self.application.model_catalog
                if path == "/v1/models/catalog"
                else self.application.respond_to_model
            )
            return RuntimeResponse(200, operation(payload))
        if path in {
            "/v1/providers/ollama/status",
            "/v1/providers/ollama/respond",
        }:
            if not self.allow_r1:
                return self.error(403, "secure_transport_required", False, request_id)
            operation = (
                self.application.ollama_provider_status
                if path == "/v1/providers/ollama/status"
                else self.application.respond_to_ollama_provider
            )
            return RuntimeResponse(200, operation(payload))
        if path == "/v1/inference/status":
            if not self.allow_r1:
                return self.error(403, "secure_transport_required", False, request_id)
            return RuntimeResponse(200, self.application.inference_lifecycle(payload))
        if path == "/v1/software/snapshot":
            if not self.allow_r1:
                return self.error(403, "secure_transport_required", False, request_id)
            return RuntimeResponse(200, self.application.software_snapshot(payload))
        if path == "/v1/security/snapshot":
            if not self.allow_r1:
                return self.error(403, "secure_transport_required", False, request_id)
            return RuntimeResponse(
                200,
                self.application.security_snapshot(
                    payload, transport_context=transport_context
                ),
            )
        if path == "/v1/security/scan":
            if not self.allow_r1:
                return self.error(403, "secure_transport_required", False, request_id)
            return RuntimeResponse(
                200,
                self.application.security_scan(
                    payload, transport_context=transport_context
                ),
            )
        if path in {
            "/v1/security/jobs/start",
            "/v1/security/jobs/status",
            "/v1/security/jobs/cancel",
            "/v1/security/jobs/history",
            "/v1/security/jobs/settings",
        }:
            if not self.allow_r1:
                return self.error(403, "secure_transport_required", False, request_id)
            operation = {
                "/v1/security/jobs/start": self.application.security_job_start,
                "/v1/security/jobs/status": self.application.security_job_status,
                "/v1/security/jobs/cancel": self.application.security_job_cancel,
                "/v1/security/jobs/history": self.application.security_job_history,
            }.get(path)
            if path == "/v1/security/jobs/settings":
                result = self.application.security_job_settings(
                    payload,
                    update="automatic_scans_enabled" in payload,
                    transport_context=transport_context,
                )
            else:
                result = operation(payload, transport_context=transport_context)
            return RuntimeResponse(200, result)
        if path in {
            "/v1/security/quarantine/prepare",
            "/v1/security/quarantine/commit",
            "/v1/security/quarantine/restore",
            "/v1/security/quarantine/cancel",
        }:
            if not self.allow_r1:
                return self.error(403, "secure_transport_required", False, request_id)
            operation = {
                "/v1/security/quarantine/prepare": (
                    self.application.security_quarantine_prepare
                ),
                "/v1/security/quarantine/commit": (
                    self.application.security_quarantine_commit
                ),
                "/v1/security/quarantine/restore": (
                    self.application.security_quarantine_restore
                ),
                "/v1/security/quarantine/cancel": (
                    self.application.security_quarantine_cancel
                ),
            }[path]
            return RuntimeResponse(
                200, operation(payload, transport_context=transport_context)
            )
        if path in {
            "/v1/software/prepare",
            "/v1/software/respond",
            "/v1/software/control",
            "/v1/software/restore",
        }:
            if not self.allow_r1:
                return self.error(403, "secure_transport_required", False, request_id)
            operation = {
                "/v1/software/prepare": self.application.software_prepare,
                "/v1/software/respond": self.application.software_respond,
                "/v1/software/control": self.application.software_control,
                "/v1/software/restore": self.application.software_restore,
            }[path]
            return RuntimeResponse(
                200, operation(payload, transport_context=transport_context)
            )
        if path in {"/v1/workspace/submit", "/v1/workspace/approval/respond"}:
            if not self.allow_r1:
                return self.error(403, "secure_transport_required", False, request_id)
            operation = (
                self.application.workspace_submit
                if path == "/v1/workspace/submit"
                else self.application.workspace_approval
            )
            from ai_native_workspace import WorkspaceBusyError

            from .ocr import OcrOperationError
            try:
                return RuntimeResponse(
                    202 if path == "/v1/workspace/submit" else 200,
                    asdict(operation(payload, transport_context=transport_context)),
                )
            except WorkspaceBusyError as error:
                code = "workspace_model_busy" if str(error) == "workspace_model_busy" else "workspace_busy"
                return self.error(409, code, True, request_id)
            except OcrOperationError as error:
                return self.error(error.status, error.code, error.retryable, request_id)
        if path in {
            "/v1/workspace/messages",
            "/v1/workspace/runs",
            "/v1/workspace/run",
        }:
            if not self.allow_r1:
                return self.error(403, "secure_transport_required", False, request_id)
            if path == "/v1/workspace/messages":
                return RuntimeResponse(
                    200,
                    {
                        "messages": [
                            asdict(item) for item in self.application.workspace_messages(payload)
                        ]
                    },
                )
            if path == "/v1/workspace/runs":
                return RuntimeResponse(
                    200,
                    {
                        "runs": [
                            asdict(item) for item in self.application.workspace_runs(payload)
                        ]
                    },
                )
            return RuntimeResponse(200, asdict(self.application.workspace_run(payload)))
        if path == "/v1/intent/compile":
            return RuntimeResponse(200, asdict(self.application.compile_intent(payload)))
        if path == "/v1/plan/execute":
            return RuntimeResponse(
                200,
                asdict(
                    self.application.execute_plan(
                        payload, transport_context=transport_context
                    )
                ),
            )
        if path == "/v1/approval/respond":
            if not self.allow_r1:
                return self.error(403, "secure_transport_required", False, request_id)
            return RuntimeResponse(
                200,
                asdict(
                    self.application.respond_to_approval(
                        payload, transport_context=transport_context
                    )
                ),
            )
        if path in {
            "/v1/tasks/detail",
            "/v1/tasks/cancel",
            "/v1/tasks/continue",
        }:
            if not self.allow_r1:
                return self.error(403, "secure_transport_required", False, request_id)
            operation = {
                "/v1/tasks/detail": self.application.task_detail,
                "/v1/tasks/cancel": self.application.cancel_task,
                "/v1/tasks/continue": self.application.continue_task,
            }[path]
            return RuntimeResponse(200, asdict(operation(payload)))
        return self.error(404, "not_found", False, request_id)

    @staticmethod
    def error(
        status: int,
        code: str,
        retryable: bool,
        request_id: str | None = None,
    ) -> RuntimeResponse:
        return RuntimeResponse(
            status,
            {
                "error": {
                    "code": code,
                    "request_id": request_id or str(uuid4()),
                    "retryable": retryable,
                }
            },
        )
