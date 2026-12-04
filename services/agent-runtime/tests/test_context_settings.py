from unittest.mock import Mock

import pytest
from ai_native_intents import (
    IntentCompiler,
    ModelHistoryMessage,
    ModelRequest,
    OllamaModelProvider,
    OpenAICompatibleModelProvider,
    OperationDefinition,
)
from ai_native_intents.provider import ContextWindowExceededError
from ai_native_linux.api_models import ModelProviderSwitch
from ai_native_linux.context_settings import ContextSettings, ContextSettingsError


class Workspace:
    busy = False
    def is_busy(self):
        return self.busy
    def configure_model(self, fn):
        if self.busy:
            raise RuntimeError("workspace_model_busy")
        return fn()


def test_settings_persist_guard_shrink_and_expire_measurement(tmp_path):
    now = [1000.0]
    workspace = Workspace()
    switch = ModelProviderSwitch(OllamaModelProvider())
    current = [1000]
    settings = ContextSettings(tmp_path / "context.db", workspace, switch,
                               usage_provider=lambda: current[0], clock=lambda: now[0])
    assert settings.status()["context_tokens"] == 32768
    assert settings.configure({"context_tokens": 65536})["context_tokens"] == 65536
    settings.check_request({"messages": [{"role": "user", "content": "x" * 20000}], "options": {"num_predict": 768}})
    with pytest.raises(ContextSettingsError, match="context_too_small"):
        settings.configure({"context_tokens": 16384})
    restarted = ContextSettings(tmp_path / "context.db", workspace, switch,
                                usage_provider=lambda: current[0], clock=lambda: now[0])
    assert restarted.status()["required_tokens"] > 16384
    now[0] += 86401
    assert restarted.configure({"context_tokens": 16384})["context_tokens"] == 16384
    current[0] = 33000
    restarted.configure({"context_tokens": 65536})
    with pytest.raises(ContextSettingsError, match="context_too_small"):
        restarted.configure({"context_tokens": 32768})
    workspace.busy = True
    with pytest.raises(RuntimeError, match="workspace_model_busy"):
        restarted.configure({"context_tokens": 65536})
    assert restarted.status()["busy"]
    for invalid in [True, 8192, "32768"]:
        with pytest.raises(ContextSettingsError):
            restarted.configure({"context_tokens": invalid})


def test_provider_switch_enforces_assembled_budget_and_passes_local_options(tmp_path):
    workspace = Workspace()
    local = OllamaModelProvider()
    switch = ModelProviderSwitch(local)
    settings = ContextSettings(tmp_path / "context.db", workspace, switch)
    settings.configure({"context_tokens": 16384})
    local._chat = Mock(return_value={"message": {"content": "ok"}})
    request = ModelRequest("hi", "en", {}, {}, "")
    assert switch.respond_chat(request) == "ok"
    assembled = local._chat.call_args.args[0]
    assert assembled["options"]["num_ctx"] == 16384
    assert settings.status()["estimated_input_tokens"] >= len(assembled["messages"][0]["content"])
    with pytest.raises(ContextWindowExceededError):
        switch.respond_chat(ModelRequest("x" * 20000, "en", {}, {}, ""))
    assert local._chat.call_count == 1
    settings.configure({"context_tokens": 65536})
    assert switch.respond_chat(request) == "ok"
    assert local._chat.call_args.args[0]["options"]["num_ctx"] == 65536
    settings.configure({"context_tokens": 16384})

    api = OpenAICompatibleModelProvider(model="m", base_url="https://example.com/v1", api_key="key")
    api._request = Mock(return_value={"choices": [{"message": {"content": "ok"}}]})
    switch.use_api(lambda: api, "api:test")
    assert switch.respond_chat(request) == "ok"
    wire = api._request.call_args.args[2]
    assert "num_ctx" not in wire and wire["max_tokens"] == 768
    assert settings.status()["provider_scope"] == "api"
    with pytest.raises(ContextWindowExceededError):
        switch.respond_chat(ModelRequest("x" * 20000, "en", {}, {}, ""))
    assert api._request.call_count == 1


def test_budget_metadata_does_not_resolve_unavailable_api_credentials(tmp_path):
    switch = ModelProviderSwitch(OllamaModelProvider())
    settings = ContextSettings(tmp_path / "context.db", Workspace(), switch)
    def unavailable():
        raise RuntimeError("credentials unavailable")
    switch.use_api(unavailable, "api:test")
    assert switch.context_tokens == 32768
    assert switch.max_output_tokens == 768
    assert settings.status()["provider_scope"] == "api"


def test_long_history_and_all_assembled_content_are_measured(tmp_path):
    local = OllamaModelProvider()
    switch = ModelProviderSwitch(local)
    settings = ContextSettings(tmp_path / "context.db", Workspace(), switch)
    settings.configure({"context_tokens": 65536})
    local._chat = Mock(return_value={"message": {"content": "ok"}})
    history = tuple(ModelHistoryMessage("user", "h" * 1000) for _ in range(16))
    assert switch.respond_chat(ModelRequest("question", "en", {}, {}, "", history=history)) == "ok"
    assert len(local._chat.call_args.args[0]["messages"]) >= 18
    assert settings.status()["estimated_input_tokens"] > 16000
    # A model tool/schema is input too, even when messages are short.
    with pytest.raises(ContextWindowExceededError):
        settings.check_request({"messages": [{"role": "user", "content": "short"}],
                                "tools": [{"description": "x" * 65536}],
                                "options": {"num_predict": 768}})


def test_initial_context_is_used_only_before_settings_exist(tmp_path):
    path = tmp_path / "context.db"
    first = ContextSettings(path, Workspace(), ModelProviderSwitch(OllamaModelProvider()),
                            initial_tokens=65536)
    assert first.status()["context_tokens"] == 65536
    first.configure({"context_tokens": 16384})
    restarted = ContextSettings(path, Workspace(), ModelProviderSwitch(OllamaModelProvider()),
                                initial_tokens=32768)
    assert restarted.status()["context_tokens"] == 16384
    with pytest.raises(ContextSettingsError, match="invalid_context_tokens"):
        ContextSettings(tmp_path / "invalid.db", Workspace(),
                        ModelProviderSwitch(OllamaModelProvider()), initial_tokens=True)


def test_compiler_propagates_context_overflow_without_provider_fallback(tmp_path):
    local = OllamaModelProvider()
    switch = ModelProviderSwitch(local)
    settings = ContextSettings(tmp_path / "context.db", Workspace(), switch)
    settings.configure({"context_tokens": 16384})
    settings.check_request = Mock(side_effect=ContextWindowExceededError("context_window_exceeded"))
    local._chat = Mock()
    definition = OperationDefinition(
        "search_documents", "documents.query.search", "Search local documents.",
        {"type": "object", "properties": {}, "required": [], "additionalProperties": False},
    )
    compiler = IntentCompiler(switch, operation_source=lambda: (definition,))
    with pytest.raises(ContextWindowExceededError, match="context_window_exceeded"):
        compiler.compile_and_plan("Find a document")
    local._chat.assert_not_called()
    assert settings.check_request.call_count == 1


def test_local_change_applies_before_commit_and_rolls_back_on_failure(tmp_path):
    path = tmp_path / "context.db"
    local = OllamaModelProvider()
    switch = ModelProviderSwitch(local)
    callback = Mock()
    settings = ContextSettings(path, Workspace(), switch, apply_local=callback)
    assert settings.configure({"context_tokens": 32768})["context_tokens"] == 32768
    callback.assert_not_called()
    settings.configure({"context_tokens": 65536})
    callback.assert_called_once_with(65536)
    callback.side_effect = TimeoutError()
    with pytest.raises(ContextSettingsError, match="context_apply_failed") as exc:
        settings.configure({"context_tokens": 32768})
    assert exc.value.status == 503
    assert settings.context_tokens == local.context_tokens == 65536
    assert ContextSettings(path, Workspace(), ModelProviderSwitch(OllamaModelProvider())).context_tokens == 65536
    switch.use_api(lambda: None, "api:test")
    settings.configure({"context_tokens": 32768})
    assert callback.call_count == 2


def test_preload_sends_num_ctx_and_verifies_actual_running_model():
    local = OllamaModelProvider(model="sample:latest")
    local._json_request = Mock(side_effect=[
        {"done": True},
        {"models": [{"name": "sample:latest", "context_length": 65536}]},
    ])
    local.apply_context_window(65536)
    assert local._json_request.call_args_list[0].args == (
        "POST", "/api/generate", {"model": "sample:latest", "prompt": "",
                                   "stream": False, "keep_alive": "10m",
                                   "options": {"num_ctx": 65536}},
    )
    assert local._json_request.call_args_list[1].args == ("GET", "/api/ps")
    local._json_request = Mock(side_effect=[
        {"done": True}, {"models": [{"name": "sample:latest", "context_length": 8192}]},
    ])
    with pytest.raises(Exception, match="not verified"):
        local.apply_context_window(65536)
    with pytest.raises(ValueError):
        local.apply_context_window(True)
