"""Runtime acceptance tests for provider selection and secret boundaries."""

from __future__ import annotations

import io
import json
import sqlite3
import sys
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from threading import Event, RLock
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.error import HTTPError

import pytest
from ai_native_browser import WebReadResult
from ai_native_intents import (
    IntentProviderUnavailableError,
    ModelRequest,
    ModelTurnKind,
    OpenAICompatibleModelProvider,
    OperationDefinition,
)
from ai_native_linux.api_models import (
    ApiModels,
    ApiModelsError,
    CredentialStore,
    ModelProviderSwitch,
)
from ai_native_linux.routing import RuntimeRouter
from ai_native_linux.web import WebOperationError, WebReadingController
from ai_native_linux.workspace_models import WorkspaceModelSelection
from ai_native_permissions import TransportContext
from ai_native_query.runtime import QueryRuntimeApplication
from ai_native_turns import TurnRequest
from ai_native_workspace import WorkspaceBusyError, WorkspaceRuntime


class Credentials:
    def __init__(self, storage="session", values=None):
        self.storage = storage
        self.values = values if values is not None else {}

    def get(self, account):
        return self.values.get(account)

    def put(self, account, key):
        self.values[account] = key
        return self.storage

    def delete(self, account):
        self.values.pop(account, None)


class LocalUnavailable:
    model = "local-model"

    def installed_models(self):
        raise IntentProviderUnavailableError("offline")

    def respond_chat(self, request):
        raise AssertionError("unexpected local fallback")

    def classify_turn(self, request):
        raise AssertionError("unexpected local fallback")

    def route(self, request):
        raise AssertionError("unexpected local fallback")

    def compile(self, request):
        raise AssertionError("unexpected local fallback")


class FakeResponse:
    def __init__(self, body):
        self.headers = {}
        self.body = io.BytesIO(json.dumps(body, ensure_ascii=False).encode())

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def read(self, amount=-1):
        return self.body.read(amount)


class Wire:
    def __init__(self, names):
        self.names = names
        self.calls = []
        self.answers = []
        self.failure = None

    def __call__(self, request, timeout):
        payload = json.loads(request.data) if request.data else None
        self.calls.append(
            (request.full_url, request.get_header("Authorization"), payload)
        )
        if self.failure is not None:
            raise self.failure
        if request.full_url.endswith("/models"):
            return FakeResponse({"data": [{"id": name} for name in self.names]})
        assert self.answers, "unexpected inference request"
        message = self.answers.pop(0)
        return FakeResponse({"choices": [{"message": message}]})


@pytest.fixture
def env(tmp_path):
    workspace = WorkspaceRuntime.__new__(WorkspaceRuntime)
    workspace._configuration_lock = RLock()
    workspace._model_sessions = 0
    workspace.store = SimpleNamespace(list_runs=lambda **_: [])
    workspace.context = lambda: SimpleNamespace(locale="en")
    workspace.model_status = lambda: {"state": "ready"}
    wire = Wire([f"model-{i:03d}" for i in range(120)] + ["x" * 200])

    def factory(**kwargs):
        return OpenAICompatibleModelProvider(**kwargs, transport=wire)

    credentials = Credentials()
    api = ApiModels(
        tmp_path / "api.sqlite", workspace, credentials=credentials, factory=factory
    )
    switch = ModelProviderSwitch(LocalUnavailable())
    workspace.model = switch
    selection = WorkspaceModelSelection(
        switch, workspace, tmp_path / "selection.sqlite", api_models=api
    )
    app = QueryRuntimeApplication(Mock(), workspace_models=selection)
    router = RuntimeRouter(app)
    return SimpleNamespace(
        workspace=workspace,
        api=api,
        switch=switch,
        selection=selection,
        app=app,
        router=router,
        wire=wire,
        credentials=credentials,
        factory=factory,
        root=tmp_path,
    )


def enable(e, key="secret-one", model="model-000"):
    snapshot = e.api.connect({"base_url": "https://EXAMPLE.test/v1/", "api_key": key})
    e.api.settings({"enabled": True})
    e.api.models({"name": model, "enabled": True})
    identity = e.api.identity(model)
    e.selection.select(identity)
    return snapshot, identity


def message(content=None, calls=None):
    return {"role": "assistant", "content": content, "tool_calls": calls}


def test_select_with_lost_session_key_has_actionable_error(env):
    _, identity = enable(env)
    env.switch.model = "local-model"
    env.api._session_key = None
    response = env.router.dispatch(
        "POST", "/v1/workspace/model/select", {"name": identity}
    )
    assert response.status == 400
    assert "api_key_required" in repr(response.payload)
    assert env.switch.model == "local-model"


def test_connect_normalization_key_security_and_failed_updates(env):
    snap, _ = enable(env)
    assert snap["base_url"] == "https://example.test/v1"
    assert snap["has_key"] is True
    assert "secret-one" not in repr(snap)
    assert b"secret-one" not in (env.root / "api.sqlite").read_bytes()
    with sqlite3.connect(env.root / "api.sqlite") as db:
        saved = db.execute("select config from api_connection").fetchone()[0]
    assert "secret-one" not in saved
    for payload in (
        {"base_url": "http://remote.test", "api_key": "test"},
        {"base_url": "https://user:pw@example.test", "api_key": "test"},
        {"base_url": "https://example.test", "api_key": "bad key"},
        {"base_url": "https://example.test", "api_key": "nönascii"},
    ):
        with pytest.raises(ApiModelsError):
            env.api.connect(payload)
    assert env.api.settings({})["base_url"] == "https://example.test/v1"


def test_connect_error_is_redacted_and_preserves_old_settings(env):
    enable(env)
    before = env.api.settings({})
    env.wire.failure = HTTPError(
        "https://example.test/v1/models", 401, "server echoed secret-two", {}, None
    )
    response = env.router.dispatch(
        "POST",
        "/v1/api/connect",
        {"base_url": "https://example.test/v1", "api_key": "secret-two"},
    )
    assert response.status == 502
    assert "api_authentication_failed" in repr(response.payload)
    assert "secret-two" not in repr(response.payload)
    assert env.api.settings({}) == before
    assert env.credentials.get(env.api.config["credential_account"]) == "secret-one"
    assert b"secret-two" not in (env.root / "api.sqlite").read_bytes()


def test_session_restart_and_secure_store_recovery(env):
    _, identity = enable(env)
    fresh = ApiModels(
        env.root / "api.sqlite",
        env.workspace,
        credentials=Credentials(),
        factory=env.factory,
    )
    assert fresh.settings({})["has_key"] is False
    with pytest.raises(ApiModelsError, match="api_key_required"):
        fresh.resolve(identity)
    persistent = Credentials("system")
    fresh.credentials = persistent
    fresh.connect(
        {"base_url": "https://example.test/v1", "api_key": "persistent-secret"}
    )
    assert fresh.settings({})["credential_storage"] == "system"
    restored = ApiModels(
        env.root / "api.sqlite",
        env.workspace,
        credentials=persistent,
        factory=env.factory,
    )
    assert restored.settings({})["has_key"] is True
    assert restored.resolve(identity).model == "model-000"
    reused = restored.connect({"base_url": "https://example.test/v1", "api_key": ""})
    assert reused["has_key"] is True
    with pytest.raises(ApiModelsError, match="api_key_required"):
        restored.connect({"base_url": "https://other.test/v1", "api_key": ""})


def test_failed_keyring_update_never_reuses_stale_key_after_restart(env):
    vault = {}

    class Backend:
        __module__ = "keyring.backends.SecretService"
        fail_write = False

        def set_password(self, service, account, key):
            if self.fail_write:
                raise RuntimeError("vault write failed")
            vault[(service, account)] = key

        def get_password(self, service, account):
            return vault.get((service, account))

    backend = Backend()
    with patch.dict(
        sys.modules, {"keyring": SimpleNamespace(get_keyring=lambda: backend)}
    ):
        env.api.credentials = CredentialStore()
        _, identity = enable(env, key="old-key")
        backend.fail_write = True
        snapshot = env.api.connect(
            {"base_url": "https://example.test/v1", "api_key": "new-key"}
        )
        assert snapshot["credential_storage"] == "session" and snapshot["has_key"]
        env.wire.answers.append(message("session key works"))
        assert (
            env.switch.respond_chat(ModelRequest("hi", "en", {}, {}, ""))
            == "session key works"
        )
        assert env.wire.calls[-1][1] == "Bearer new-key"
        assert list(vault.values()) == ["old-key"]
        restarted = ApiModels(
            env.root / "api.sqlite",
            env.workspace,
            credentials=CredentialStore(),
            factory=env.factory,
        )
        assert restarted.settings({})["has_key"] is False
        with pytest.raises(ApiModelsError, match="api_key_required"):
            restarted.resolve(identity)
        with pytest.raises(ApiModelsError, match="api_key_required"):
            restarted.connect({"base_url": "https://example.test/v1", "api_key": ""})
        env.api.connect({"base_url": "https://other.test/v1", "api_key": "other-key"})
        with pytest.raises(ApiModelsError, match="api_key_required"):
            env.api.connect({"base_url": "https://example.test/v1", "api_key": ""})


def test_credential_store_uses_approved_system_backend_across_sessions():
    vault = {}

    class Backend:
        __module__ = "keyring.backends.SecretService"

        def set_password(self, service, account, key):
            vault[(service, account)] = key

        def get_password(self, service, account):
            return vault.get((service, account))

    backend = Backend()
    with patch.dict(
        sys.modules, {"keyring": SimpleNamespace(get_keyring=lambda: backend)}
    ):
        first = CredentialStore()
        assert first.put("account", "test-secret") == "system"
        second = CredentialStore()
        assert second.get("account") == "test-secret"
        assert second.get("other") is None


def test_credential_store_falls_back_to_session_on_backend_failure():
    class Backend:
        __module__ = "keyring.backends.SecretService"

        def set_password(self, *args):
            raise RuntimeError("unavailable")

        def get_password(self, *args):
            raise RuntimeError("unavailable")

    with patch.dict(sys.modules, {"keyring": SimpleNamespace(get_keyring=Backend)}):
        first = CredentialStore()
        assert first.put("account", "test-secret") == "session"
        assert first.get("account") == "test-secret"
        assert CredentialStore().get("account") is None


def test_catalog_pagination_search_toggle_and_invalid_mutation(env):
    env.api.connect({"base_url": "https://example.test/v1", "api_key": "test-key"})
    first = env.api.models({})
    assert (
        first["total"] == 121
        and len(first["models"]) == 50
        and first["next_offset"] == 50
    )
    second = env.api.models({"offset": 50})
    assert second["offset"] == 50 and len(second["models"]) == 50
    assert env.api.models({"search": "MODEL-01"})["filtered_total"] == 10
    env.api.models({"all": True, "enabled": True})
    assert env.api.settings({})["enabled_count"] == 121
    before = env.api.models({})
    with pytest.raises(ApiModelsError):
        env.api.models({"all": True, "enabled": False, "offset": -1})
    assert env.api.models({}) == before
    env.api.models({"all": True, "enabled": False})
    assert env.api.settings({})["enabled_count"] == 0


def test_two_thousand_models_remain_paginated_under_frame_limit(env):
    env.wire.names = [f"m-{index:04d}-" + "x" * 185 for index in range(2000)]
    env.api.connect({"base_url": "https://example.test/v1", "api_key": "test-key"})
    env.api.settings({"enabled": True})
    env.api.models({"all": True, "enabled": True})
    assert env.api.settings({})["total"] == 2000
    api_page = env.router.dispatch("POST", "/v1/api/models", {"offset": 1950})
    assert api_page.status == 200 and len(api_page.payload["models"]) == 50
    workspace_page = env.router.dispatch(
        "POST", "/v1/workspace/models", {"offset": 1950}
    )
    assert workspace_page.status == 200 and workspace_page.payload["total"] == 2000
    for response in (api_page, workspace_page):
        assert (
            len(json.dumps(response.payload, ensure_ascii=False).encode("utf-8"))
            < 48_000
        )


def test_busy_prevents_mutations_and_selection(env):
    _, identity = enable(env)
    before = env.api.settings({})
    env.workspace.store = SimpleNamespace(list_runs=lambda **_: [object()])
    with pytest.raises(WorkspaceBusyError):
        env.api.settings({"enabled": False})
    with pytest.raises(WorkspaceBusyError):
        env.api.models({"all": True, "enabled": False})
    with pytest.raises(WorkspaceBusyError):
        env.api.connect({"base_url": "https://other.test", "api_key": "other-key"})
    with pytest.raises(WorkspaceBusyError):
        env.selection.select(identity)
    assert env.api.settings({}) == before
    assert env.switch.model == identity


def test_disabled_api_no_local_fallback_and_model_restores(env):
    _, identity = enable(env, model="x" * 200)
    assert len(identity) == 221
    assert env.selection.status()["state"] == "ready"
    restored_switch = ModelProviderSwitch(LocalUnavailable())
    restored = WorkspaceModelSelection(
        restored_switch,
        env.workspace,
        env.root / "selection.sqlite",
        api_models=env.api,
    )
    assert restored_switch.model == identity
    assert restored.status()["state"] == "ready"
    env.api.settings({"enabled": False})
    assert restored.status()["state"] == "unavailable"
    with pytest.raises(IntentProviderUnavailableError):
        restored_switch.respond_chat(ModelRequest("hi", "en", {}, {}, ""))
    assert restored_switch.model == identity


def test_selected_api_refreshes_credentials_without_local_fallback(env):
    _, identity = enable(env)
    env.wire.answers.append(message("first"))
    assert env.switch.respond_chat(ModelRequest("hi", "en", {}, {}, "")) == "first"
    env.api.connect({"base_url": "https://example.test/v1", "api_key": "secret-two"})
    env.wire.answers.append(message("second"))
    assert env.switch.respond_chat(ModelRequest("hi", "en", {}, {}, "")) == "second"
    calls = [call for call in env.wire.calls if call[0].endswith("/chat/completions")]
    assert [call[1] for call in calls] == ["Bearer secret-one", "Bearer secret-two"]
    assert env.switch.model == identity


def test_router_secure_busy_and_secret_redaction(env):
    endpoints = ("/v1/api/settings", "/v1/api/connect", "/v1/api/models")
    for path in endpoints:
        assert (
            RuntimeRouter(env.app, allow_r1=False).dispatch("POST", path, {}).status
            == 403
        )
    response = env.router.dispatch(
        "POST",
        endpoints[1],
        {"base_url": "https://example.test/v1", "api_key": "secret-one"},
    )
    assert response.status == 200 and "secret-one" not in repr(response.payload)
    assert env.router.dispatch("POST", endpoints[0], {"enabled": True}).status == 200
    assert (
        env.router.dispatch("POST", endpoints[2], {"all": True, "enabled": True}).status
        == 200
    )
    assert env.router.dispatch("POST", "/v1/workspace/models", {}).status == 200
    env.workspace.store = SimpleNamespace(list_runs=lambda **_: [object()])
    response = env.router.dispatch("POST", endpoints[0], {"enabled": False})
    assert response.status == 409 and "secret-one" not in repr(response.payload)
    assert env.api.settings({})["enabled"] is True


def test_selected_provider_across_semantic_and_web_source_flow(env):
    _, identity = enable(env)
    op = OperationDefinition(
        "plan_open_url",
        "browser.url.plan",
        "Open a website",
        {
            "type": "object",
            "properties": {"url": {"type": "string"}},
            "required": ["url"],
            "additionalProperties": False,
        },
    )
    request = ModelRequest(
        "open https://example.org/", "en", {}, {}, "", operation_definitions=(op,)
    )
    tool = {
        "type": "function",
        "id": "call1",
        "function": {
            "name": "plan_open_url",
            "arguments": json.dumps({"url": "https://example.org/", "confidence": 0.9}),
        },
    }
    env.wire.answers.extend(
        [
            message('{"kind":"chat","language":"en","confidence":1}'),
            message("hello"),
            message("", [tool]),
            message("", [tool]),
            message("The page says 42."),
        ]
    )
    assert env.switch.classify_turn(TurnRequest("hello", "en", ()))["kind"] == "chat"
    assert env.switch.respond_chat(ModelRequest("hello", "en", {}, {}, "")) == "hello"
    assert env.switch.route(request).kind == ModelTurnKind.ACTION
    assert env.switch.compile(request)["operations"][0]["kind"] == "plan_open_url"
    reader = SimpleNamespace(
        read=lambda url: WebReadResult(
            url, url, "Fixture", "Routine service note. " * 500 + "The answer is 42.", False, False, ()
        )
    )
    web = WebReadingController(
        env.root / "web.sqlite", reader=reader, workspace=env.workspace
    )
    web.settings({"enabled": True})
    transport = TransportContext.internal()
    source = web.read({"url": "https://example.org/"}, transport_context=transport)
    answer = web.ask(
        {"source_id": source["source_id"], "text": "What is the answer?"},
        transport_context=transport,
    )
    assert "42" in answer["answer"] and answer["source_url"] == "https://example.org/"
    assert any(item["start"] > 6000 for item in answer["evidence"])
    calls = [call for call in env.wire.calls if call[0].endswith("/chat/completions")]
    assert all(call[2]["model"] == "model-000" for call in calls)
    assert env.switch.model == identity
    assert "The answer is 42" in calls[-1][2]["messages"][-1]["content"]
    assert "tools" not in calls[-1][2]
    env.api.settings({"enabled": False})
    with pytest.raises(WebOperationError, match="web_model_unavailable"):
        web.ask(
            {"source_id": source["source_id"], "text": "Repeat?"},
            transport_context=transport,
        )


@pytest.mark.parametrize("storage", ["session", "system"])
@pytest.mark.parametrize(
    "operation", ["settings", "one_model", "all_models", "same_url", "new_url"]
)
def test_sqlite_commit_failure_preserves_active_settings_and_key(
    env, storage, operation
):
    env.credentials.storage = storage
    _, identity = enable(env)
    before = deepcopy(env.api.config)
    before_snapshot = env.api.settings({})
    before_credentials = dict(env.credentials.values)
    real_connect = sqlite3.connect

    class FailedCommit:
        def __init__(self, *args, **kwargs):
            self.db = real_connect(*args, **kwargs)

        def __enter__(self):
            return self.db.__enter__()

        def __exit__(self, *_):
            # Exercise the failure after INSERT, before a successful COMMIT.
            self.db.rollback()
            self.db.close()
            raise sqlite3.OperationalError("test commit failure")

    requests = {
        "settings": ("/v1/api/settings", {"enabled": False}),
        "one_model": ("/v1/api/models", {"name": "model-000", "enabled": False}),
        "all_models": ("/v1/api/models", {"all": True, "enabled": False}),
        "same_url": (
            "/v1/api/connect",
            {"base_url": "https://example.test/v1", "api_key": "replacement-secret"},
        ),
        "new_url": (
            "/v1/api/connect",
            {"base_url": "https://other.test/v1", "api_key": "replacement-secret"},
        ),
    }
    path, payload = requests[operation]
    with patch("ai_native_linux.api_models.sqlite3.connect", side_effect=FailedCommit):
        response = env.router.dispatch("POST", path, payload)
    assert response.status == 503
    assert "api_settings_save_failed" in repr(response.payload)
    assert "replacement-secret" not in repr(response.payload)
    assert env.api.config == before
    assert env.api.settings({}) == before_snapshot
    assert env.credentials.values == before_credentials
    with real_connect(env.root / "api.sqlite") as db:
        assert (
            json.loads(db.execute("SELECT config FROM api_connection").fetchone()[0])
            == before
        )
    restarted = ApiModels(
        env.root / "api.sqlite",
        env.workspace,
        credentials=env.credentials,
        factory=env.factory,
    )
    assert restarted.config == before
    env.wire.answers.append(message("unchanged connection"))
    assert (
        env.switch.respond_chat(ModelRequest("hello", "en", {}, {}, ""))
        == "unchanged connection"
    )
    assert env.wire.calls[-1][1] == "Bearer secret-one"
    assert env.switch.model == identity
    # A failed connection must also release its single-flight slot.
    env.api.connect({"base_url": "https://example.test/v1", "api_key": ""})


def slow_catalog(env):
    entered, release = Event(), Event()

    def transport(request, timeout):
        if request.full_url.endswith("/models"):
            entered.set()
            assert release.wait(10), "test did not release catalog request"
        return env.wire(request, timeout)

    env.api.factory = lambda **kwargs: OpenAICompatibleModelProvider(
        **kwargs, transport=transport
    )
    return entered, release


def test_slow_catalog_keeps_reads_and_model_sessions_available(env):
    enable(env)
    before = env.api.settings({})
    entered, release = slow_catalog(env)
    with ThreadPoolExecutor(max_workers=3) as pool:
        connection = pool.submit(
            env.api.connect,
            {"base_url": "https://example.test/v1", "api_key": "new-key"},
        )
        try:
            assert entered.wait(2)

            def use_current_model():
                assert env.api.settings({}) == before
                assert env.api.models({})["total"] == 121
                assert env.selection.catalog()["models"]
                with env.workspace.model_session():
                    env.wire.answers.append(message("old connection still works"))
                    return env.switch.respond_chat(
                        ModelRequest("hello", "en", {}, {}, "")
                    )

            assert (
                pool.submit(use_current_model).result(timeout=2)
                == "old connection still works"
            )
            assert env.wire.calls[-1][1] == "Bearer secret-one"
            concurrent = pool.submit(
                env.api.connect,
                {"base_url": "https://other.test/v1", "api_key": "other-key"},
            )
            with pytest.raises(ApiModelsError, match="api_connection_busy"):
                concurrent.result(timeout=2)
        finally:
            release.set()
        assert connection.result(timeout=2)["base_url"] == before["base_url"]
    env.wire.answers.append(message("new connection works"))
    assert (
        env.switch.respond_chat(ModelRequest("hello", "en", {}, {}, ""))
        == "new connection works"
    )
    assert env.wire.calls[-1][1] == "Bearer new-key"


@pytest.mark.parametrize("change", ["toggle", "one_model", "all_models", "active_task"])
def test_slow_catalog_cannot_overwrite_new_settings_or_an_active_task(env, change):
    enable(env)
    old_credentials = dict(env.credentials.values)
    entered, release = slow_catalog(env)
    with ThreadPoolExecutor(max_workers=2) as pool:
        connection = pool.submit(
            env.api.connect,
            {"base_url": "https://other.test/v1", "api_key": "discarded-key"},
        )
        try:
            assert entered.wait(2)

            def intervene():
                if change == "toggle":
                    return env.api.settings({"enabled": False})
                if change == "one_model":
                    return env.api.models({"name": "model-001", "enabled": True})
                if change == "all_models":
                    return env.api.models({"all": True, "enabled": True})
                env.workspace.store = SimpleNamespace(list_runs=lambda **_: [object()])

            pool.submit(intervene).result(timeout=2)
            confirmed = deepcopy(env.api.config)
        finally:
            release.set()
        expected = WorkspaceBusyError if change == "active_task" else ApiModelsError
        with pytest.raises(expected) as error:
            connection.result(timeout=2)
        if change != "active_task":
            assert error.value.code == "api_settings_changed"
    assert env.api.config == confirmed
    assert env.credentials.values == old_credentials


def test_legacy_url_key_migrates_to_a_versioned_credential_reference(env):
    enable(env)
    legacy = {
        key: value
        for key, value in env.api.config.items()
        if key != "credential_account"
    }
    legacy["credential_storage"] = "system"
    legacy_account = env.api.account(legacy["base_url"])
    env.credentials.storage = "system"
    env.credentials.put(legacy_account, "legacy-key")
    with sqlite3.connect(env.root / "api.sqlite") as db:
        db.execute("UPDATE api_connection SET config=?", (json.dumps(legacy),))
    restored = ApiModels(
        env.root / "api.sqlite",
        env.workspace,
        credentials=env.credentials,
        factory=env.factory,
    )
    restored.connect({"base_url": legacy["base_url"], "api_key": ""})
    assert restored.config["credential_account"] != legacy_account
    assert legacy_account not in env.credentials.values
    env.wire.answers.append(message("legacy key migrated"))
    assert (
        restored.resolve(restored.identity("model-000")).respond_chat(
            ModelRequest("hello", "en", {}, {}, "")
        )
        == "legacy key migrated"
    )
    assert env.wire.calls[-1][1] == "Bearer legacy-key"
