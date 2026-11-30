"""Installed Ollama model selection for the workspace's shared intent provider."""

import json
import sqlite3
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import RLock

from ai_native_intents import IntentProviderError, OllamaModelProvider
from ai_native_workspace import WorkspaceRuntime


class WorkspaceModelSelection:
    def __init__(
        self,
        provider: OllamaModelProvider,
        workspace: WorkspaceRuntime,
        state_path: Path,
        *,
        default_status: Callable[[], dict[str, object]] | None = None,
        api_models=None,
    ) -> None:
        self.provider = provider
        self.workspace = workspace
        self.default_model = provider.model
        self.default_status = default_status
        self.api_models = api_models
        self.local = getattr(provider, "local", provider)
        self.state_path = Path(state_path)
        self._lock = RLock()
        self._capabilities: dict[tuple[str, str], bool] = {}
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.state_path) as connection:
            connection.execute(
                "CREATE TABLE IF NOT EXISTS workspace_model (id INTEGER PRIMARY KEY CHECK(id = 1), name TEXT NOT NULL)"
            )
            row = connection.execute(
                "SELECT name FROM workspace_model WHERE id = 1"
            ).fetchone()
        if row is not None:
            name = row[0]
            if (
                isinstance(name, str)
                and 0 < len(name) <= 221
                and not any(ord(c) < 32 for c in name)
            ):
                if api_models is not None and name.startswith("api:"):
                    self.provider.use_api(lambda: api_models.resolve(name), name)
                else:
                    self.provider.model = name

    def catalog(self, *, offset=0, full=False) -> dict[str, object]:
        # Lock order is workspace -> selection -> API settings, also for reads.
        busy = self.workspace.is_busy()
        with self._lock:
            local_errors = []
            try:
                installed = self.local.installed_models()
            except IntentProviderError:
                if self.api_models is None:
                    raise
                installed = []
                local_errors = [{"name": "Ollama", "code": "local_catalog_unavailable"}]

            def inspect(item: dict[str, object]):
                key = (item["name"], item["digest"])
                supported = self._capabilities.get(key)
                if supported is None:
                    try:
                        supported = self.local.supports_completion(item["name"])
                    except IntentProviderError:
                        # A failed inspection must not hide healthy models or
                        # become a cached negative result on the next refresh.
                        return item, key, None
                return item, key, supported

            with ThreadPoolExecutor(max_workers=8) as pool:
                inspected = list(pool.map(inspect, installed))
            self._capabilities = {
                key: supported
                for _, key, supported in inspected
                if supported is not None
            }
            models = [
                {
                    "name": item["name"],
                    "display_name": item["name"],
                    "size_bytes": item["size_bytes"],
                }
                for item, _, supported in inspected
                if supported
            ]
            if self.api_models is not None:
                for model in models:
                    model["provider"] = "ollama"
                models.extend(self.api_models.catalog())
            models.sort(key=lambda item: item["display_name"].casefold())
            active = next((m for m in models if m["name"] == self.provider.model), None)
            result = {
                "schema_version": 1,
                "active_model": self.provider.model,
                "busy": busy,
                "models": models if full else models[offset : offset + 30],
                "errors": local_errors
                + [
                    {"name": item["name"], "code": "model_inspection_unavailable"}
                    for item, _, supported in inspected
                    if supported is None
                ][:20],
            }
            if self.api_models is not None:
                display_name = self.provider.model
                if active:
                    display_name = active["display_name"]
                elif self.provider.model.startswith("api:"):
                    display_name = self.provider.model.split(":", 2)[-1]
                result["active_model_display_name"] = display_name
            result["total"] = len(models)
            if not full:
                while (
                    result["models"]
                    and len(json.dumps(result, ensure_ascii=False).encode()) > 48_000
                ):
                    result["models"].pop()
                following = offset + len(result["models"])
                result["next_offset"] = following if following < len(models) else None
            return result

    def select(self, name: str) -> dict[str, object]:
        catalog = self.catalog(full=True)
        if name not in {item["name"] for item in catalog["models"]}:
            raise ValueError("model_not_available")

        def apply() -> dict[str, object]:
            with self._lock, sqlite3.connect(self.state_path) as connection:
                if self.api_models is not None and name.startswith("api:"):
                    self.api_models.resolve(name)
                connection.execute(
                    "INSERT INTO workspace_model(id, name) VALUES(1, ?) ON CONFLICT(id) DO UPDATE SET name = excluded.name",
                    (name,),
                )
                connection.commit()
                if self.api_models is not None and name.startswith("api:"):
                    self.provider.use_api(lambda: self.api_models.resolve(name), name)
                else:
                    self.provider.model = name
            result = {"schema_version": 1, "active_model": name}
            if self.api_models is not None:
                result["active_model_display_name"] = next(
                    m["display_name"] for m in catalog["models"] if m["name"] == name
                )
            return result

        return self.workspace.configure_model(apply)

    def status(self) -> dict[str, object]:
        with self._lock:
            if self.api_models is not None and self.provider.model.startswith("api:"):
                return self.api_models.status(self.provider.model)
            health = self.provider.health()
            if health.available:
                status = {"state": "ready", "installed": True}
            elif (
                self.provider.model == self.default_model
                and self.default_status is not None
            ):
                try:
                    status = dict(self.default_status())
                except Exception:
                    status = {
                        "state": "error",
                        "installed": False,
                        "reason": "model_status_unavailable",
                    }
            else:
                status = {
                    "state": "unavailable",
                    "installed": False,
                    "reason": health.reason,
                }
            return {**status, "name": self.provider.model}
