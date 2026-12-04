"""One user-managed API connection, with keys outside the settings database."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path
from threading import BoundedSemaphore, RLock
from uuid import uuid4


class ApiModelsError(RuntimeError):
    def __init__(self, code, status=400):
        self.code, self.status = code, status
        super().__init__(code)


class CredentialStore:
    """Use only OS-backed keyring implementations; otherwise session memory."""

    def __init__(self):
        self.backend = None
        try:
            import keyring

            backend = keyring.get_keyring()
            if type(backend).__module__ in {
                "keyring.backends.Windows",
                "keyring.backends.SecretService",
                "keyring.backends.macOS",
            }:
                self.backend = backend
        except Exception:
            pass
        self.memory = {}

    def get(self, account):
        if account in self.memory:
            return self.memory[account]
        if self.backend is not None:
            try:
                return self.backend.get_password("ai-native-linux.api", account)
            except Exception:
                pass
        return None

    def put(self, account, key):
        self.memory[account] = key
        if self.backend is not None:
            try:
                self.backend.set_password("ai-native-linux.api", account, key)
                return "system"
            except Exception:
                pass
        return "session"

    def delete(self, account):
        self.memory.pop(account, None)
        if self.backend is not None:
            try:
                self.backend.delete_password("ai-native-linux.api", account)
            except Exception:
                # Unreferenced vault entries are never selected by the runtime.
                pass


class ModelProviderSwitch:
    """Keep compiler, router, chat and source readers on the same provider."""

    def __init__(self, local):
        self.local = local
        self.active = local
        self.selection = local.model
        self.context_policy = None

    @property
    def model(self):
        return self.selection

    @model.setter
    def model(self, name):
        self.local.model = name
        self.active = self.local
        self.selection = name

    def use_api(self, provider, identity):
        self.active = provider
        self.selection = identity

    def __getattr__(self, name):
        if name == "context_tokens":
            policy = self.__dict__.get("context_policy")
            return policy.context_tokens if policy is not None else self.local.context_tokens
        if name == "max_output_tokens":
            return getattr(self.local, "max_output_tokens", 768)
        if callable(self.active):
            try:
                provider = self.active()
            except ApiModelsError:
                from ai_native_intents import IntentProviderUnavailableError

                raise IntentProviderUnavailableError("api_model_unavailable") from None
        else:
            provider = self.active
        if self.context_policy is not None:
            provider.context_policy = self.context_policy
            provider.context_tokens = self.context_policy.context_tokens
        return getattr(provider, name)


class ApiModels:
    def __init__(self, state_path: Path, workspace, *, credentials=None, factory=None):
        self.path = Path(state_path)
        self.workspace = workspace
        self.credentials = credentials or CredentialStore()
        self.factory = factory
        self.lock = RLock()
        self._connection_slot = BoundedSemaphore(1)
        self._revision = 0
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.path) as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS api_connection (id INTEGER PRIMARY KEY CHECK(id=1), config TEXT NOT NULL)"
            )
            row = db.execute("SELECT config FROM api_connection WHERE id=1").fetchone()
        self.config = (
            json.loads(row[0])
            if row
            else {
                "enabled": False,
                "base_url": "",
                "models": [],
                "enabled_models": [],
                "credential_storage": "session",
                "catalog_loaded": False,
            }
        )
        self._session_key = None

    def _key(self, url):
        if url != self.config["base_url"]:
            return None
        if self.config["credential_storage"] == "session":
            # A failed vault write may leave an older credential behind. Never
            # resurrect it after a session-only key has replaced it.
            return self._session_key
        return self.credentials.get(self._credential_account())

    def _credential_account(self):
        # Read existing installations that used a single URL-based vault entry.
        return self.config.get(
            "credential_account", self.account(self.config["base_url"])
        )

    def _discard_credential(self, account):
        delete = getattr(self.credentials, "delete", None)
        if delete is not None:
            try:
                delete(account)
            except Exception:
                pass

    @staticmethod
    def account(url):
        return hashlib.sha256(url.encode()).hexdigest()

    def identity(self, name):
        return "api:" + self.account(self.config["base_url"])[:16] + ":" + name

    def _provider(self, *, url=None, key=None, model="catalog"):
        from ai_native_intents import OpenAICompatibleModelProvider

        return (self.factory or OpenAICompatibleModelProvider)(
            base_url=url or self.config["base_url"],
            api_key=key
            if key is not None
            else self._key(self.config["base_url"]) or "",
            model=model,
        )

    def _save(self, candidate):
        try:
            with sqlite3.connect(self.path) as db:
                db.execute(
                    "INSERT INTO api_connection VALUES(1,?) ON CONFLICT(id) DO UPDATE SET config=excluded.config",
                    (json.dumps(candidate),),
                )
        except sqlite3.Error:
            raise ApiModelsError("api_settings_save_failed", 503) from None

    def _publish(self, candidate):
        # Caller holds self.lock. COMMIT must finish before readers see changes.
        self._save(candidate)
        self.config = candidate
        self._revision += 1

    def _snapshot(self):
        return {
            "schema_version": 1,
            "enabled": self.config["enabled"],
            "base_url": self.config["base_url"],
            "has_key": bool(self._key(self.config["base_url"])),
            "credential_storage": self.config["credential_storage"],
            "catalog_loaded": self.config["catalog_loaded"],
            "total": len(self.config["models"]),
            "enabled_count": len(self.config["enabled_models"]),
        }

    def settings(self, payload):
        if not payload:
            with self.lock:
                return self._snapshot()
        if set(payload) != {"enabled"} or type(payload["enabled"]) is not bool:
            raise ApiModelsError("api_invalid_settings")

        def apply():
            with self.lock:
                self._publish({**self.config, "enabled": payload["enabled"]})
                return self._snapshot()

        return self.workspace.configure_model(apply)

    def connect(self, payload):
        from ai_native_intents import IntentProviderError, normalize_api_base_url

        if set(payload) - {"base_url", "api_key"} or "base_url" not in payload:
            raise ApiModelsError("api_invalid_settings")
        try:
            url = normalize_api_base_url(payload["base_url"])
        except (TypeError, ValueError):
            raise ApiModelsError("api_invalid_url") from None
        key = payload.get("api_key")
        if key is not None and (
            not isinstance(key, str)
            or len(key) > 4096
            or any(ord(c) < 33 or ord(c) > 126 for c in key)
        ):
            raise ApiModelsError("api_invalid_key")

        def prepare():
            with self.lock:
                # Empty input reuses a key only for this exact normalized URL.
                secret = key or self._key(url) or ""
                if not secret:
                    raise ApiModelsError("api_key_required")
                return self._revision, secret

        def apply(revision, secret, names):
            with self.lock:
                if self._revision != revision:
                    raise ApiModelsError("api_settings_changed", 409)
                old = self.config
                old_account = self._credential_account()
                # Stage a new credential without overwriting the active key.
                # SQLite publishes its reference only after the catalog is saved.
                account = self.account(url) + ":" + uuid4().hex
                try:
                    storage = self.credentials.put(account, secret)
                    candidate = {
                        "enabled": old["enabled"],
                        "base_url": url,
                        "models": names,
                        "enabled_models": [
                            m for m in old["enabled_models"] if m in names
                        ]
                        if url == old["base_url"]
                        else [],
                        "credential_storage": storage,
                        "catalog_loaded": True,
                        "requires_key": True,
                        "credential_account": account,
                    }
                    self._publish(candidate)
                except Exception:
                    self._discard_credential(account)
                    raise
                self._session_key = secret if storage == "session" else None
                if old["base_url"]:
                    self._discard_credential(old_account)
                return self._snapshot()

        if not self._connection_slot.acquire(blocking=False):
            raise ApiModelsError("api_connection_busy", 409)
        try:
            revision, secret = self.workspace.configure_model(prepare)
            # The HTTP request owns neither the Workspace nor settings lock.
            try:
                models = self._provider(url=url, key=secret).list_models()
            except IntentProviderError as error:
                raise ApiModelsError(
                    getattr(error, "code", "api_unavailable"), 502
                ) from None
            names = sorted({m["id"] for m in models}, key=str.casefold)
            return self.workspace.configure_model(
                lambda: apply(revision, secret, names)
            )
        finally:
            self._connection_slot.release()

    def models(self, payload):
        if set(payload) - {"search", "offset", "name", "enabled", "all"}:
            raise ApiModelsError("api_invalid_settings")
        mutation = "name" in payload or "all" in payload
        search, offset = payload.get("search", ""), payload.get("offset", 0)
        if (
            not isinstance(search, str)
            or len(search) > 200
            or type(offset) is not int
            or offset < 0
            or ("enabled" in payload and not mutation)
        ):
            raise ApiModelsError("api_invalid_settings")

        def apply():
            with self.lock:
                if mutation:
                    if type(payload.get("enabled")) is not bool or (
                        "name" in payload
                    ) == ("all" in payload):
                        raise ApiModelsError("api_invalid_settings")
                    enabled = set(self.config["enabled_models"])
                    if "all" in payload:
                        if payload["all"] is not True:
                            raise ApiModelsError("api_invalid_settings")
                        enabled = (
                            set(self.config["models"]) if payload["enabled"] else set()
                        )
                    else:
                        name = payload["name"]
                        if name not in self.config["models"]:
                            raise ApiModelsError("api_model_not_available")
                        if payload["enabled"]:
                            enabled.add(name)
                        else:
                            enabled.discard(name)
                    self._publish({**self.config, "enabled_models": sorted(enabled)})
                names = [
                    m
                    for m in self.config["models"]
                    if search.casefold() in m.casefold()
                ]
                page = names[offset : offset + 50]
                return {
                    **self._snapshot(),
                    "offset": offset,
                    "filtered_total": len(names),
                    "models": [
                        {"name": m, "enabled": m in self.config["enabled_models"]}
                        for m in page
                    ],
                    "next_offset": offset + len(page)
                    if offset + len(page) < len(names)
                    else None,
                }

        return self.workspace.configure_model(apply) if mutation else apply()

    def catalog(self):
        with self.lock:
            if not self.config["enabled"]:
                return []
            return [
                {"name": self.identity(m), "display_name": m, "provider": "api"}
                for m in self.config["enabled_models"]
            ]

    def resolve(self, identity):
        with self.lock:
            item = next((m for m in self.catalog() if m["name"] == identity), None)
            if item is None:
                raise ApiModelsError("api_model_not_available")
            if self.config.get("requires_key") and not self._key(
                self.config["base_url"]
            ):
                raise ApiModelsError("api_key_required")
            return self._provider(model=item["display_name"])

    def status(self, identity):
        with self.lock:
            try:
                provider = self.resolve(identity)
            except ApiModelsError as error:
                return {
                    "name": identity,
                    "display_name": identity.split(":", 2)[-1],
                    "provider": "api",
                    "state": "unavailable",
                    "installed": False,
                    "reason": error.code,
                }
            # A catalog is not a generation check. Do not run a paid health request.
            return {
                "name": identity,
                "display_name": provider.model,
                "provider": "api",
                "state": "ready",
                "installed": True,
            }
