"""Explicit file selection, private snapshots and cancellable local OCR jobs."""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import sqlite3
import stat
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path
from threading import Event, RLock
from uuid import UUID, uuid4

from ai_native_ocr import OcrEngine, OcrError
from ai_native_permissions import (
    CapabilityInvocation,
    CapabilityPolicy,
    ExecutionContext,
    ExecutionPhase,
    PermissionGateway,
    PhasePolicy,
    RiskLevel,
    TransportKind,
)

from .source_questions import SourceQuestionError, answer_source_question, clean_text


class OcrOperationError(RuntimeError):
    def __init__(self, code, status=409, retryable=False):
        self.code, self.status, self.retryable = code, status, retryable
        super().__init__(code)


def _identity(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _opened_path(fd):
    if os.name != "nt":
        return Path(os.readlink(f"/proc/self/fd/{fd}")).resolve(strict=True)
    import msvcrt
    from ctypes import wintypes

    function = ctypes.WinDLL("kernel32", use_last_error=True).GetFinalPathNameByHandleW
    function.argtypes = [
        wintypes.HANDLE,
        wintypes.LPWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
    ]
    function.restype = wintypes.DWORD
    buffer = ctypes.create_unicode_buffer(32768)
    count = function(msvcrt.get_osfhandle(fd), buffer, len(buffer), 0)
    if not count or count >= len(buffer):
        raise OSError("unable to verify source handle")
    value = buffer.value
    if value.startswith("\\\\?\\UNC\\"):
        value = "\\\\" + value[8:]
    elif value.startswith("\\\\?\\"):
        value = value[4:]
    return Path(value).resolve(strict=True)


class OcrController:
    RECEIPT_TTL = 600
    SOURCE_TTL = 24 * 3600
    FINAL = {"completed", "partial", "failed", "cancelled", "interrupted"}

    def __init__(
        self,
        state_path,
        *,
        engine=None,
        allowed_roots,
        workspace=None,
        available=lambda: True,
        clock=time.time,
        recover=True,
    ):
        self.path = Path(state_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.staging = self.path.with_suffix(".staging")
        if self.path.is_symlink() or self.staging.is_symlink():
            raise ValueError("unsafe OCR storage")
        self.staging.mkdir(mode=0o700, exist_ok=True)
        self.staging.chmod(0o700)
        self.roots = tuple(Path(root).resolve(strict=True) for root in allowed_roots)
        self.engine = engine or OcrEngine()
        self.workspace, self.available, self.clock = workspace, available, clock
        self._lock, self._closed, self._active = RLock(), False, None
        self._events = {}
        self._activated = False
        self._pool = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="document-ocr"
        )
        self.gateway = PermissionGateway(
            (
                CapabilityPolicy(
                    "documents.ocr.extract",
                    RiskLevel.READ_ONLY,
                    False,
                    frozenset({"source_id"}),
                    frozenset({"source_id"}),
                    (
                        PhasePolicy(
                            ExecutionPhase.EXECUTE,
                            frozenset(
                                {TransportKind.INTERNAL, TransportKind.UNIX_PEER}
                            ),
                            frozenset({"filesystem.read-content"}),
                        ),
                    ),
                ),
            ),
            capability_source=lambda: (
                ("documents.ocr.extract",) if self.available() else ()
            ),
        )
        with self._db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS ocr_config(id INTEGER PRIMARY KEY,
                    enabled INTEGER NOT NULL, languages TEXT NOT NULL, revision INTEGER NOT NULL);
                INSERT OR IGNORE INTO ocr_config VALUES(1,0,'["auto"]',0);
                CREATE TABLE IF NOT EXISTS ocr_receipts(id TEXT PRIMARY KEY,
                    principal TEXT NOT NULL, payload TEXT NOT NULL, expires REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS ocr_jobs(id TEXT PRIMARY KEY,
                    principal TEXT NOT NULL, payload TEXT NOT NULL, created REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS ocr_sources(id TEXT PRIMARY KEY,
                    principal TEXT NOT NULL, payload TEXT NOT NULL, created REAL NOT NULL);
            """)
        self.path.chmod(0o600)
        if recover:
            self.activate()

    def activate(self):
        """Recover only after the runtime acquired its unique transport."""
        with self._lock, self._db() as db:
            if self._activated:
                return
            self._activated = True
            # Old settings stored a manual language choice. Preserve the enabled
            # state but invalidate results created under the old selection.
            legacy = (
                db.execute("SELECT languages FROM ocr_config WHERE id=1").fetchone()[0]
                != '["auto"]'
            )
            if legacy:
                db.execute(
                    "UPDATE ocr_config SET languages=?,revision=revision+1 WHERE id=1",
                    ('["auto"]',),
                )
                db.execute("DELETE FROM ocr_sources")
                for identifier, raw in db.execute(
                    "SELECT id,payload FROM ocr_jobs"
                ).fetchall():
                    job = json.loads(raw)
                    job.update(source_id=None, pages=[])
                    if job["state"] in {"completed", "partial"}:
                        job["error_code"] = "ocr_settings_changed"
                    db.execute(
                        "UPDATE ocr_jobs SET payload=? WHERE id=?",
                        (json.dumps(job), identifier),
                    )
            db.execute("DELETE FROM ocr_receipts")
            for identifier, raw in db.execute(
                "SELECT id,payload FROM ocr_jobs"
            ).fetchall():
                job = json.loads(raw)
                if job["state"] not in self.FINAL:
                    job.update(
                        state="interrupted",
                        error_code="ocr_interrupted",
                        source_id=None,
                    )
                    db.execute(
                        "UPDATE ocr_jobs SET payload=? WHERE id=?",
                        (json.dumps(job), identifier),
                    )
        for file in self.staging.glob("*.input"):
            self._discard(file.name)

    @contextmanager
    def _db(self):
        db = sqlite3.connect(self.path, timeout=2)
        try:
            with db:
                yield db
        finally:
            db.close()

    def _config(self, db):
        enabled, revision = db.execute(
            "SELECT enabled,revision FROM ocr_config WHERE id=1"
        ).fetchone()
        return bool(enabled), revision

    def _gate(self, transport, identifier):
        if self._closed or not self.available():
            raise OcrOperationError("ocr_unavailable", 503)
        with self._db() as db:
            enabled, revision = self._config(db)
        if not enabled:
            raise OcrOperationError("ocr_disabled")
        decision = self.gateway.evaluate(
            CapabilityInvocation(
                identifier,
                identifier,
                "step_ocr_extract",
                "documents.ocr.extract",
                ExecutionPhase.EXECUTE,
                {"source_id": identifier},
                "R0",
                False,
                ExecutionContext(transport, frozenset({"filesystem.read-content"})),
            )
        )
        if not decision.allowed:
            raise OcrOperationError("ocr_permission_denied", 403)
        return revision

    def settings(self, payload):
        if set(payload) - {"enabled"}:
            raise ValueError("unknown OCR setting")
        if "enabled" in payload and type(payload["enabled"]) is not bool:
            raise ValueError("enabled must be boolean")
        with self._lock, self._db() as db:
            enabled, revision = self._config(db)
            if payload:
                enabled = payload.get("enabled", enabled)
                db.execute(
                    "UPDATE ocr_config SET enabled=?,revision=? WHERE id=1",
                    (int(enabled), revision + 1),
                )
                receipts = db.execute("SELECT id FROM ocr_receipts").fetchall()
                db.execute("DELETE FROM ocr_receipts")
                db.execute("DELETE FROM ocr_sources")
                for job_id, raw in db.execute(
                    "SELECT id,payload FROM ocr_jobs"
                ).fetchall():
                    job = json.loads(raw)
                    job.update(source_id=None, pages=[])
                    if job["state"] in {"completed", "partial"}:
                        job["error_code"] = "ocr_settings_changed"
                    db.execute(
                        "UPDATE ocr_jobs SET payload=? WHERE id=?",
                        (json.dumps(job), job_id),
                    )
                for event in self._events.values():
                    event.set()
                for (identifier,) in receipts:
                    self._discard(identifier + ".input")
        return {
            "schema_version": 1,
            "enabled": enabled,
            "available": bool(self.available()),
            "model_available": self.workspace is not None,
            "engine": asdict(self.engine.status()),
            "limits": asdict(self.engine.limits),
        }

    def _allowed(self, path):
        return any(path.is_relative_to(root) for root in self.roots)

    def _open_source(self, value):
        path = Path(value)
        if not path.is_absolute() or ".." in path.parts or str(path).startswith("\\\\"):
            raise OcrOperationError("ocr_invalid_source", 400)
        if any(
            part.is_symlink() or (hasattr(part, "is_junction") and part.is_junction())
            for part in (path, *path.parents)
        ):
            raise OcrOperationError("ocr_invalid_source", 400)
        resolved = path.resolve(strict=True)
        if not self._allowed(resolved):
            raise OcrOperationError("ocr_source_not_permitted", 403)
        before = resolved.stat(follow_symlinks=False)
        if not stat.S_ISREG(before.st_mode):
            raise OcrOperationError("ocr_invalid_source", 400)
        if before.st_size > self.engine.limits.max_bytes:
            raise OcrOperationError("ocr_too_large", 413)
        fd = os.open(
            resolved,
            os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0),
        )
        try:
            info = os.fstat(fd)
            if _identity(before) != _identity(info) or not self._allowed(
                _opened_path(fd)
            ):
                raise OcrOperationError("ocr_source_changed", 409)
            return fd, resolved, info
        except BaseException:
            os.close(fd)
            raise

    def _discard(self, name):
        if not name.endswith(".input"):
            return
        try:
            if str(UUID(name[:-6])) != name[:-6]:
                return
            path = self.staging / name
            if path.exists() and not path.is_symlink():
                path.chmod(0o600)
            path.unlink(missing_ok=True)
        except (OSError, ValueError):
            pass

    def prepare(self, payload, *, transport_context):
        if (
            set(payload) != {"path"}
            or not isinstance(payload["path"], str)
            or len(payload["path"]) > 4096
        ):
            raise ValueError("exactly a path is required")
        identifier = str(uuid4())
        with self._lock:
            revision = self._gate(transport_context, identifier)
        destination = self.staging / (identifier + ".input")
        try:
            fd, original, info = self._open_source(payload["path"])
            digest, size = hashlib.sha256(), 0
            with os.fdopen(fd, "rb") as source, destination.open("xb") as target:
                while chunk := source.read(65536):
                    size += len(chunk)
                    if size > self.engine.limits.max_bytes:
                        raise OcrOperationError("ocr_too_large", 413)
                    digest.update(chunk)
                    target.write(chunk)
                if _identity(os.fstat(source.fileno())) != _identity(info):
                    raise OcrOperationError("ocr_source_changed")
            destination.chmod(0o400)
            receipt = {
                "original": str(original),
                "identity": _identity(info),
                "source_name": clean_text(original.name),
                "sha256": digest.hexdigest(),
                "size_bytes": size,
                "revision": revision,
            }
            with self._lock, self._db() as db:
                if self._gate(transport_context, identifier) != revision:
                    raise OcrOperationError("ocr_settings_changed")
                for (old,) in db.execute(
                    "SELECT id FROM ocr_receipts WHERE expires<=?", (self.clock(),)
                ).fetchall():
                    self._discard(old + ".input")
                db.execute("DELETE FROM ocr_receipts WHERE expires<=?", (self.clock(),))
                if db.execute("SELECT COUNT(*) FROM ocr_receipts").fetchone()[0] >= 8:
                    raise OcrOperationError("ocr_busy", 429, True)
                db.execute(
                    "INSERT INTO ocr_receipts VALUES(?,?,?,?)",
                    (
                        identifier,
                        transport_context.principal,
                        json.dumps(receipt),
                        self.clock() + self.RECEIPT_TTL,
                    ),
                )
            return {
                "schema_version": 1,
                "receipt_id": identifier,
                "source_name": receipt["source_name"],
                "size_bytes": size,
                "expires_in_seconds": self.RECEIPT_TTL,
            }
        except OcrOperationError:
            self._discard(identifier + ".input")
            raise
        except (OSError, ValueError):
            self._discard(identifier + ".input")
            raise OcrOperationError("ocr_unreadable", 400) from None

    def start(self, payload, *, transport_context):
        if set(payload) != {"receipt_id"} or not isinstance(payload["receipt_id"], str):
            raise ValueError("receipt_id required")
        receipt_id = payload["receipt_id"]
        with self._lock, self._db() as db:
            revision = self._gate(transport_context, str(uuid4()))
            if self._active:
                raise OcrOperationError("ocr_busy", 429, True)
            row = db.execute(
                "SELECT payload FROM ocr_receipts WHERE id=? AND principal=? AND expires>?",
                (receipt_id, transport_context.principal, self.clock()),
            ).fetchone()
            if row is None:
                raise OcrOperationError("ocr_receipt_unavailable", 404)
            receipt = json.loads(row[0])
            try:
                fd, _, info = self._open_source(receipt["original"])
                os.close(fd)
                if (
                    list(_identity(info)) != receipt["identity"]
                    or receipt["revision"] != revision
                ):
                    raise OcrOperationError("ocr_source_changed")
            except (OSError, OcrOperationError):
                db.execute("DELETE FROM ocr_receipts WHERE id=?", (receipt_id,))
                db.commit()
                self._discard(receipt_id + ".input")
                raise OcrOperationError("ocr_source_changed") from None
            db.execute("DELETE FROM ocr_receipts WHERE id=?", (receipt_id,))
            job_id, event = str(uuid4()), Event()
            job = {
                "schema_version": 1,
                "job_id": job_id,
                "state": "queued",
                "source_id": None,
                "source_name": receipt["source_name"],
                "page_count": 0,
                "pages": [],
                "partial": False,
                "truncated": False,
                "error_code": None,
            }
            self._save_job(db, job, transport_context.principal)
            db.commit()
            self._active, self._events[job_id] = job_id, event
            try:
                self._pool.submit(
                    self._run,
                    job,
                    receipt_id,
                    receipt,
                    revision,
                    transport_context.principal,
                    event,
                )
            except RuntimeError:
                self._active = None
                self._events.pop(job_id, None)
                self._discard(receipt_id + ".input")
                job.update(state="failed", error_code="ocr_unavailable")
                self._save_job(db, job, transport_context.principal)
            return json.loads(json.dumps(job))

    def _save_job(self, db, job, principal):
        db.execute(
            "INSERT INTO ocr_jobs VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload",
            (job["job_id"], principal, json.dumps(job), self.clock()),
        )
        db.execute(
            "DELETE FROM ocr_jobs WHERE id NOT IN (SELECT id FROM ocr_jobs ORDER BY created DESC,rowid DESC LIMIT 64)"
        )

    def _run(self, job, receipt_id, receipt, revision, principal, event):
        try:
            with self._lock, self._db() as db:
                if self._closed:
                    return
                if event.is_set():
                    job.update(state="cancelled", error_code="ocr_cancelled")
                    self._save_job(db, job, principal)
                    return
                job["state"] = "running"
                self._save_job(db, job, principal)
            path = self.staging / (receipt_id + ".input")
            if hashlib.sha256(path.read_bytes()).hexdigest() != receipt["sha256"]:
                raise OcrError("source_changed")
            result = asdict(
                self.engine.extract(
                    path,
                    source_name=receipt["source_name"],
                    cancel=event.is_set,
                )
            )
            for page in result["pages"]:
                page["text"] = clean_text(page["text"])
            usable = any(page["text"].strip() for page in result["pages"])
            job.update(
                state="partial" if result["partial"] or not usable else "completed",
                page_count=result["page_count"],
                partial=result["partial"] or not usable,
                truncated=result["truncated"],
                error_code=None if usable else "ocr_no_text",
            )
            budget = 24000
            for page in result["pages"]:
                text = clean_text(page["text"])[:512]
                encoded = text.encode("utf-8")[:budget]
                text = encoded.decode("utf-8", errors="ignore")
                budget -= len(text.encode("utf-8"))
                job["pages"].append(
                    {
                        **page,
                        "text": text,
                        "preview_truncated": len(text) < len(page["text"]),
                    }
                )
            with self._lock, self._db() as db:
                enabled, current = self._config(db)
                if self._closed:
                    return
                if (
                    event.is_set()
                    or not enabled
                    or current != revision
                    or not self.available()
                ):
                    job.update(
                        state="cancelled",
                        source_id=None,
                        error_code="ocr_cancelled",
                        pages=[],
                    )
                elif usable:
                    job["source_id"] = str(uuid4())
                    db.execute(
                        "DELETE FROM ocr_sources WHERE created<=?",
                        (self.clock() - self.SOURCE_TTL,),
                    )
                    db.execute(
                        "INSERT INTO ocr_sources VALUES(?,?,?,?)",
                        (job["source_id"], principal, json.dumps(result), self.clock()),
                    )
                    db.execute(
                        "DELETE FROM ocr_sources WHERE id NOT IN (SELECT id FROM ocr_sources ORDER BY created DESC,rowid DESC LIMIT 32)"
                    )
                self._save_job(db, job, principal)
        except Exception as error:
            with self._lock, self._db() as db:
                if not self._closed:
                    code = (
                        "ocr_" + error.code
                        if isinstance(error, OcrError)
                        else "ocr_failed"
                    )
                    cancelled = event.is_set() or code == "ocr_cancelled"
                    job.update(
                        state="cancelled" if cancelled else "failed",
                        source_id=None,
                        error_code="ocr_cancelled" if cancelled else code,
                    )
                    self._save_job(db, job, principal)
        finally:
            self._discard(receipt_id + ".input")
            with self._lock:
                if self._active == job["job_id"]:
                    self._active = None
                self._events.pop(job["job_id"], None)

    def status(self, payload, *, transport_context):
        if set(payload) - {"job_id"} or (
            payload and not isinstance(payload["job_id"], str)
        ):
            raise ValueError("invalid job ID")
        with self._lock, self._db() as db:
            if payload:
                row = db.execute(
                    "SELECT payload FROM ocr_jobs WHERE id=? AND principal=?",
                    (payload["job_id"], transport_context.principal),
                ).fetchone()
            else:
                row = db.execute(
                    "SELECT payload FROM ocr_jobs WHERE principal=? ORDER BY created DESC,rowid DESC LIMIT 1",
                    (transport_context.principal,),
                ).fetchone()
            if row is None:
                if payload:
                    raise OcrOperationError("ocr_job_unavailable", 404)
                return {"schema_version": 1, "job": None}
            return json.loads(row[0])

    def cancel(self, payload, *, transport_context):
        if set(payload) != {"job_id"}:
            raise ValueError("job_id required")
        with self._lock:
            job = self.status(payload, transport_context=transport_context)
            if job["state"] in self.FINAL:
                return job
            event = self._events.get(job["job_id"])
            if event is not None:
                event.set()
                job.update(state="cancelling", error_code=None)
                with self._db() as db:
                    self._save_job(db, job, transport_context.principal)
            return job

    def ask(self, payload, *, transport_context):
        if set(payload) != {"source_id", "text"} or not all(
            isinstance(payload[k], str) for k in payload
        ):
            raise ValueError("source_id and text required")
        question = payload["text"].strip()
        if not question or len(question) > 2000 or "\x00" in question:
            raise ValueError("invalid question")
        with self._lock, self._db() as db:
            revision = self._gate(transport_context, str(uuid4()))
            row = db.execute(
                "SELECT payload FROM ocr_sources WHERE id=? AND principal=? AND created>?",
                (
                    payload["source_id"],
                    transport_context.principal,
                    self.clock() - self.SOURCE_TTL,
                ),
            ).fetchone()
            if row is None:
                raise OcrOperationError("ocr_source_unavailable", 404)
            result = json.loads(row[0])
        text = "\n\n".join(
            f"Page {page['number']} ({page['method']}):\n{page['text']}"
            for page in result["pages"]
            if page["text"].strip()
        )
        try:
            answer, shortened = answer_source_question(
                self.workspace, question, result["source_name"], text
            )
        except SourceQuestionError as error:
            status = 502 if str(error) == "model_invalid_response" else 503
            raise OcrOperationError(str(error), status, True) from None
        with self._lock:
            if self._gate(transport_context, str(uuid4())) != revision:
                raise OcrOperationError("ocr_settings_changed")
        # Keep UTF-8 plus JSON escaping safely below the 64-KiB IPC frame.
        wire_answer = answer.encode("utf-8")[:16000].decode("utf-8", errors="ignore")
        return {
            "schema_version": 1,
            "source_id": payload["source_id"],
            "source_name": result["source_name"],
            "answer": wire_answer,
            "source_truncated": shortened or result["partial"] or result["truncated"],
            "answer_truncated": len(wire_answer) < len(answer),
        }

    def close(self):
        if not self._activated:
            self._closed = True
            self._pool.shutdown(wait=True, cancel_futures=True)
            return
        with self._lock, self._db() as db:
            self._closed = True
            for event in self._events.values():
                event.set()
            for identifier, raw in db.execute(
                "SELECT id,payload FROM ocr_jobs"
            ).fetchall():
                job = json.loads(raw)
                if job["state"] not in self.FINAL:
                    job.update(
                        state="interrupted",
                        source_id=None,
                        error_code="ocr_interrupted",
                    )
                    db.execute(
                        "UPDATE ocr_jobs SET payload=? WHERE id=?",
                        (json.dumps(job), identifier),
                    )
        self._pool.shutdown(wait=True, cancel_futures=True)
        with self._db() as db:
            db.execute("DELETE FROM ocr_receipts")
        for file in self.staging.glob("*.input"):
            self._discard(file.name)
