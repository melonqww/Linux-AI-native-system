"""Persisted model request budget and conservative usage telemetry."""
from __future__ import annotations

import sqlite3
import time
from pathlib import Path
from threading import RLock

from ai_native_intents.context_budget import estimate_input_tokens
from ai_native_intents.provider import ContextWindowExceededError


class ContextSettingsError(RuntimeError):
    def __init__(self, code, status=400):
        self.code, self.status = code, status
        super().__init__(code)


class ContextSettings:
    CHOICES = (16384, 32768, 65536)
    MEASUREMENT_TTL = 24 * 3600

    def __init__(self, path, workspace, provider_switch, *, usage_provider=None, clock=time.time, initial_tokens=32768, apply_local=None):
        if type(initial_tokens) is not int or initial_tokens not in self.CHOICES:
            raise ContextSettingsError("invalid_context_tokens")
        self.path = Path(path)
        self.workspace = workspace
        self.provider_switch = provider_switch
        self.usage_provider = usage_provider
        self.clock = clock
        self.apply_local = apply_local
        self.lock = RLock()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.path) as db:
            db.execute("CREATE TABLE IF NOT EXISTS model_context (id INTEGER PRIMARY KEY CHECK(id=1), tokens INTEGER NOT NULL, input_tokens INTEGER, reserve INTEGER, measured_at REAL)")
            db.execute("INSERT OR IGNORE INTO model_context VALUES (1,?,NULL,NULL,NULL)", (initial_tokens,))
            row = db.execute("SELECT tokens FROM model_context WHERE id=1").fetchone()
        if row[0] not in self.CHOICES:
            raise ContextSettingsError("context_settings_invalid", 503)
        self.context_tokens = row[0]
        provider_switch.context_policy = self
        provider_switch.local.context_policy = self
        provider_switch.local.context_tokens = self.context_tokens
        workspace.on_context_compressed = self.reset_measurement

    def reset_measurement(self):
        # Old generation telemetry describes the pre-compression projection.
        with self.lock, sqlite3.connect(self.path) as db:
            db.execute("UPDATE model_context SET input_tokens=NULL,reserve=NULL,measured_at=NULL WHERE id=1")

    def _snapshot(self, busy):
        compression = getattr(self.workspace, "compression_status", lambda: {"state": "idle", "error": None})()
        with self.lock, sqlite3.connect(self.path) as db:
            _, measured, reserve, measured_at = db.execute(
                "SELECT tokens,input_tokens,reserve,measured_at FROM model_context WHERE id=1"
            ).fetchone()
            if measured_at is None or self.clock() - measured_at > self.MEASUREMENT_TTL or measured_at > self.clock():
                measured, reserve = None, None
            current = self.usage_provider() if self.usage_provider else None
            if type(current) is not int or current < 0:
                current = None
            estimated = max(x for x in (measured, current) if x is not None) if measured is not None or current is not None else None
            output_reserve = max(512, reserve or 0, self.provider_switch.max_output_tokens) if estimated is not None else None
            return {"schema_version": 1, "context_tokens": self.context_tokens,
                    "choices": list(self.CHOICES), "estimated_input_tokens": estimated,
                    "reserved_output_tokens": output_reserve,
                    "required_tokens": estimated + output_reserve if estimated is not None else None,
                    "estimate": True, "measurement": "conservative_estimate",
                    "provider_scope": "local" if self.provider_switch.active is self.provider_switch.local else "api",
                    "busy": busy, "compression": compression}

    def status(self):
        return self._snapshot(self.workspace.is_busy())

    def configure(self, payload):
        if type(payload) is not dict or set(payload) != {"context_tokens"} or type(payload["context_tokens"]) is not int or payload["context_tokens"] not in self.CHOICES:
            raise ContextSettingsError("invalid_context_tokens")
        selected = payload["context_tokens"]
        def apply():
            snapshot = self._snapshot(False)
            if selected < self.context_tokens and snapshot["required_tokens"] is not None and snapshot["required_tokens"] > selected:
                raise ContextSettingsError("context_too_small", 409)
            if selected == self.context_tokens:
                return snapshot
            with self.lock:
                try:
                    with sqlite3.connect(self.path) as db:
                        db.execute("UPDATE model_context SET tokens=? WHERE id=1", (selected,))
                        if self.provider_switch.active is self.provider_switch.local and self.apply_local is not None:
                            self.apply_local(selected)
                        db.commit()
                except Exception:
                    # The transaction rolls back and the published policy stays unchanged.
                    # A timed-out daemon may still finish later; future requests carry
                    # the unchanged window explicitly.
                    raise ContextSettingsError("context_apply_failed", 503) from None
                self.context_tokens = selected
                self.provider_switch.local.context_tokens = selected
            return self._snapshot(False)
        return self.workspace.configure_model(apply)

    def check_request(self, payload):
        # Include all assembled messages, tool/schema definitions and framing;
        # UTF-8 byte count is a conservative estimate, not a tokenizer result.
        estimated = estimate_input_tokens(payload)
        options = payload.get("options", {})
        requested = options.get("num_predict", 0) if isinstance(options, dict) else 0
        reserve = max(512, requested if type(requested) is int and requested > 0 else 0)
        with self.lock, sqlite3.connect(self.path) as db:
            db.execute("UPDATE model_context SET input_tokens=?,reserve=?,measured_at=? WHERE id=1",
                       (estimated, reserve, self.clock()))
            db.commit()
            if estimated + reserve > self.context_tokens:
                raise ContextWindowExceededError("context_window_exceeded")
