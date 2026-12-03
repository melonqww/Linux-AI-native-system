"""User-selected public sources and read-only model questions for the panel."""

from __future__ import annotations

import json
import sqlite3
import time
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path
from threading import BoundedSemaphore, RLock
from uuid import UUID, uuid4

from ai_native_browser import WebReader, WebReadError
from ai_native_permissions import (
    CapabilityInvocation,
    CapabilityPolicy,
    ExecutionContext,
    ExecutionPhase,
    PermissionGateway,
    PhasePolicy,
    RiskLevel,
    TransportContext,
    TransportKind,
)

from .source_questions import SourceQuestionError, answer_source_question


class WebOperationError(RuntimeError):
    def __init__(self, code: str, status: int = 503, retryable: bool = False):
        self.code, self.status, self.retryable = code, status, retryable
        super().__init__(code)


class WebReadingController:
    SOURCE_TTL = 24 * 60 * 60
    MAX_SOURCES = 64
    MAX_MODEL_TEXT = 6_000
    MAX_DISPLAY_BYTES = 24_000
    MAX_RESPONSE_BYTES = 48_000

    @staticmethod
    def _clean_text(value: str) -> str:
        return "".join(
            char if (ord(char) >= 32 and ord(char) != 127) or char in "\n\t" else " "
            for char in value.encode("utf-8", errors="replace").decode("utf-8")
        )

    @classmethod
    def _fit_wire_text(cls, payload, field):
        """Leave room for the authenticated IPC envelope, including JSON escaping."""
        original = payload[field]

        def size():
            return len(json.dumps(payload, ensure_ascii=False).encode("utf-8"))

        if size() <= cls.MAX_RESPONSE_BYTES:
            return False
        low, high = 0, len(original)
        while low < high:
            middle = (low + high + 1) // 2
            payload[field] = original[:middle]
            if size() <= cls.MAX_RESPONSE_BYTES:
                low = middle
            else:
                high = middle - 1
        payload[field] = original[:low]
        if size() > cls.MAX_RESPONSE_BYTES:
            raise WebOperationError("web_invalid_response", 502)
        return True

    def __init__(
        self,
        state_path: Path,
        *,
        reader=None,
        workspace=None,
        available=lambda: True,
        clock=time.time,
    ):
        self.path = Path(state_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.reader = reader or WebReader()
        self.workspace = workspace
        self.available = available
        self.clock = clock
        self._lock = RLock()
        self._slots = BoundedSemaphore(2)
        self.gateway = PermissionGateway(
            (
                CapabilityPolicy(
                    "browser.page.read",
                    RiskLevel.READ_ONLY,
                    False,
                    frozenset({"url"}),
                    frozenset({"url"}),
                    (
                        PhasePolicy(
                            ExecutionPhase.EXECUTE,
                            frozenset(
                                {TransportKind.INTERNAL, TransportKind.UNIX_PEER}
                            ),
                            frozenset({"browser.read-public-page"}),
                        ),
                    ),
                ),
            ),
            capability_source=self._capabilities,
        )
        with self._connection() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS web_settings (
                    id INTEGER PRIMARY KEY CHECK(id=1), enabled INTEGER NOT NULL,
                    revision INTEGER NOT NULL);
                INSERT OR IGNORE INTO web_settings VALUES(1,0,0);
                CREATE TABLE IF NOT EXISTS web_sources (
                    id TEXT PRIMARY KEY, principal TEXT NOT NULL,
                    created REAL NOT NULL, payload TEXT NOT NULL);
            """)
        self.path.chmod(0o600)

    @contextmanager
    def _connection(self):
        db = sqlite3.connect(self.path, timeout=2.0)
        try:
            with db:
                yield db
        finally:
            db.close()

    def _capabilities(self):
        return ("browser.page.read",) if self.available() else ()

    def _configuration(self, db):
        enabled, revision = db.execute(
            "SELECT enabled, revision FROM web_settings WHERE id=1"
        ).fetchone()
        return bool(enabled), revision

    def settings(self, payload: dict[str, object]) -> dict[str, object]:
        if payload and (
            set(payload) != {"enabled"} or type(payload["enabled"]) is not bool
        ):
            raise ValueError("invalid web settings")
        with self._lock, self._connection() as db:
            if payload:
                db.execute(
                    "UPDATE web_settings SET enabled=?, revision=revision+1 WHERE id=1",
                    (int(payload["enabled"]),),
                )
                db.execute("DELETE FROM web_sources")
            enabled, _ = self._configuration(db)
        return {
            "schema_version": 1,
            "enabled": enabled,
            "available": bool(self.available()),
            "model_available": self.workspace is not None,
            "limits": {
                "max_text_chars": self.MAX_DISPLAY_BYTES,
                "model_text_chars": self.MAX_MODEL_TEXT,
            },
            "limitations": [
                "public_pages_only",
                "javascript_not_executed",
                "no_login_or_forms",
            ],
        }

    def _authorize(self, url, transport):
        with self._connection() as db:
            enabled, revision = self._configuration(db)
        if not enabled:
            raise WebOperationError("web_disabled", 409)
        if not self.available():
            raise WebOperationError("web_unavailable")
        identifier = str(uuid4())
        decision = self.gateway.evaluate(
            CapabilityInvocation(
                identifier,
                identifier,
                "step_web_read",
                "browser.page.read",
                ExecutionPhase.EXECUTE,
                {"url": url},
                "R0",
                False,
                ExecutionContext(transport, frozenset({"browser.read-public-page"})),
            )
        )
        if not decision.allowed:
            raise WebOperationError("web_permission_denied", 403)
        return revision

    def read(self, payload, *, transport_context: TransportContext):
        if set(payload) != {"url"} or not isinstance(payload["url"], str):
            raise ValueError("exactly url is required")
        url = payload["url"].strip()
        if not url or len(url) > 4_096:
            raise WebOperationError("web_invalid_url", 400)
        with self._lock:
            revision = self._authorize(url, transport_context)
        if not self._slots.acquire(blocking=False):
            raise WebOperationError("web_busy", 429, True)
        try:
            try:
                result = asdict(self.reader.read(url))
            except WebReadError as error:
                status = {
                    "invalid_url": 400,
                    "address_blocked": 403,
                    "timeout": 504,
                }.get(error.code, 502)
                raise WebOperationError(
                    "web_" + error.code, status, status >= 500
                ) from None
            for key in ("text", "title", "requested_url", "final_url"):
                result[key] = self._clean_text(result[key])
            if not result["text"].strip():
                raise WebOperationError("web_no_readable_text", 502)
            encoded = result["text"].encode("utf-8")
            if len(encoded) > self.MAX_DISPLAY_BYTES:
                result["text"] = encoded[: self.MAX_DISPLAY_BYTES].decode(
                    "utf-8", errors="ignore"
                )
                result["truncated"] = result["partial"] = True
                result["limitations"] = (
                    *result["limitations"],
                    "runtime_excerpt_limit",
                )
            if self._fit_wire_text(result, "text"):
                result["truncated"] = result["partial"] = True
            with self._lock, self._connection() as db:
                enabled, current_revision = self._configuration(db)
                if not enabled or current_revision != revision or not self.available():
                    raise WebOperationError("web_settings_changed", 409)
                now = self.clock()
                db.execute(
                    "DELETE FROM web_sources WHERE created <= ?",
                    (now - self.SOURCE_TTL,),
                )
                source_id = str(uuid4())
                db.execute(
                    "INSERT INTO web_sources VALUES(?,?,?,?)",
                    (source_id, transport_context.principal, now, json.dumps(result)),
                )
                db.execute(
                    "DELETE FROM web_sources WHERE id NOT IN "
                    "(SELECT id FROM web_sources "
                    "ORDER BY created DESC,rowid DESC LIMIT ?)",
                    (self.MAX_SOURCES,),
                )
            return {"schema_version": 1, "source_id": source_id, **result}
        finally:
            self._slots.release()

    def ask(self, payload, *, transport_context: TransportContext):
        if set(payload) != {"source_id", "text"}:
            raise ValueError("source_id and text required")
        source_id, question = payload["source_id"], payload["text"]
        if not isinstance(source_id, str) or not isinstance(question, str):
            raise ValueError("invalid source question")
        try:
            if str(UUID(source_id)) != source_id:
                raise ValueError("invalid source ID")
        except (ValueError, AttributeError):
            raise WebOperationError("web_source_unavailable", 404) from None
        question = question.strip()
        if not question or len(question) > 2_000 or "\x00" in question:
            raise ValueError("invalid question")
        with self._lock, self._connection() as db:
            row = db.execute(
                "SELECT payload FROM web_sources "
                "WHERE id=? AND principal=? AND created>?",
                (
                    source_id,
                    transport_context.principal,
                    self.clock() - self.SOURCE_TTL,
                ),
            ).fetchone()
            if row is None:
                raise WebOperationError("web_source_unavailable", 404)
            source = json.loads(row[0])
            revision = self._authorize(source["requested_url"], transport_context)
        try:
            reply = answer_source_question(
                self.workspace,
                question,
                f"{source['final_url']}\nTitle: {source['title']}",
                source["text"],
                kind="PAGE",
                max_chars=self.MAX_MODEL_TEXT,
            )
        except SourceQuestionError as error:
            code = {
                "model_unavailable": "model_unavailable",
                "provider_unavailable": "web_model_unavailable",
                "model_invalid_response": "web_model_invalid_response",
            }[str(error)]
            raise WebOperationError(
                code, 502 if code.endswith("invalid_response") else 503, True
            ) from None
        with self._lock, self._connection() as db:
            enabled, current_revision = self._configuration(db)
            if not enabled or current_revision != revision or not self.available():
                raise WebOperationError("web_settings_changed", 409)
        response = {
            "schema_version": 1,
            "source_id": source_id,
            "answer": reply.answer,
            "source_url": source["final_url"],
            "title": source["title"],
            "source_truncated": source["partial"]
            or source["truncated"]
            or reply.selection.limited,
            "answer_truncated": False,
            **reply.metadata(),
        }
        if self._fit_wire_text(response, "answer"):
            response["answer_truncated"] = True
            response.update(reply.metadata(response["answer"]))
        return response
