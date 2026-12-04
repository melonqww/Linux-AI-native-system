import json
import os
import time
from unittest.mock import Mock
from urllib.request import urlopen

import pytest
from ai_native_intents import (
    ContextWindowExceededError,
    OllamaModelProvider,
    TaskContext,
)
from ai_native_linux.api_models import ModelProviderSwitch
from ai_native_linux.context_settings import ContextSettings
from ai_native_linux.routing import RuntimeRouter
from ai_native_permissions import TransportContext
from ai_native_query.runtime import QueryRuntimeApplication
from ai_native_workspace import WorkspaceRuntime, WorkspaceStore
from ai_native_workspace.contracts import MessageKind, MessageRole
from ai_native_workspace.input_policy import WorkspaceAttachment


def workspace(tmp_path):
    provider = ModelProviderSwitch(OllamaModelProvider())
    store = WorkspaceStore(tmp_path / "workspace.db")
    runtime = WorkspaceRuntime(store, provider, None, None, lambda: TaskContext(locale="en"))
    settings = ContextSettings(tmp_path / "context.db", runtime, provider,
                               usage_provider=runtime.context_usage)
    return provider, store, runtime, settings


def test_authenticated_settings_persist_and_reject_busy_or_small_window(tmp_path):
    provider, store, runtime, settings = workspace(tmp_path)
    app = QueryRuntimeApplication(None, workspace_controller=runtime, context_settings=settings)
    router = RuntimeRouter(app)
    try:
        assert router.dispatch("POST", "/v1/workspace/context/status", {}).payload["context_tokens"] == 32768
        update = {"context_tokens": 65536}
        assert router.dispatch("POST", "/v1/workspace/context/update", update).status == 200
        assert provider.context_tokens == 65536
        with runtime.model_session():
            assert router.dispatch("POST", "/v1/workspace/context/update", {"context_tokens": 16384}).status == 409
        for index in range(18):
            store.append_message(MessageRole.USER, MessageKind.CONVERSATION, f"{index}:" + "data " * 400)
        status = settings.status()
        assert status["required_tokens"] > 32768
        assert router.dispatch("POST", "/v1/workspace/context/update", {"context_tokens": 32768}).payload["error"]["code"] == "context_too_small"
        assert provider.context_tokens == 65536
        insecure = RuntimeRouter(app, allow_r1=False)
        assert insecure.dispatch("POST", "/v1/workspace/context/status", {}).status == 403
        assert "workspace.context.update" not in insecure.dispatch("GET", "/v1/capabilities").payload["capabilities"]
    finally:
        runtime.close()


def test_larger_window_retains_more_history_and_capacity_error_never_retries_without_history(tmp_path):
    provider, store, runtime, settings = workspace(tmp_path)
    try:
        settings.configure({"context_tokens": 16384})
        for index in range(30):
            role = MessageRole.USER if index % 2 == 0 else MessageRole.ASSISTANT
            store.append_message(role, MessageKind.CONVERSATION, f"message {index}: " + "detail " * 140)
        small = runtime._conversation_history("not-current")
        settings.configure({"context_tokens": 65536})
        large = runtime._conversation_history("not-current")
        assert len(large) > 12 and len(large) > len(small)
        assert large[-1].content.startswith("message 29:")
        provider.local.respond_chat = Mock(side_effect=ContextWindowExceededError("context_window_exceeded"))
        with pytest.raises(ContextWindowExceededError):
            runtime._respond_chat("Repeat the last point", "en", "not-current")
        assert provider.local.respond_chat.call_count == 1
    finally:
        runtime.close()


def test_async_context_failure_is_visible_and_does_not_call_tools(tmp_path):
    provider, store, runtime, settings = workspace(tmp_path)
    runtime.document_answer = Mock(side_effect=ContextWindowExceededError("context_window_exceeded"))
    try:
        run = runtime.submit("Explain the document", transport_context=TransportContext.internal(),
                             attachments=(WorkspaceAttachment("document", "note.txt",
                                          "11111111-1111-4111-8111-111111111111"),))
        deadline = time.monotonic() + 5
        while store.run(run.run_id).finished_at is None:
            assert time.monotonic() < deadline
            time.sleep(0.01)
        assert store.run(run.run_id).stage == "failed"
        assert "context is full" in store.list_messages()[-1].content
        assert runtime.document_answer.call_count == 1
    finally:
        runtime.close()


def test_long_stored_task_result_with_server_marker_is_valid_history(tmp_path):
    provider, store, runtime, settings = workspace(tmp_path)
    try:
        store.append_message(MessageRole.ASSISTANT, MessageKind.TASK_RESULT, "a" * 16000)
        history = runtime._conversation_history("not-current")
        assert len(history) == 1
        from ai_native_intents import ModelRequest

        assert provider.local._history_messages(ModelRequest("Explain", "en", {}, {}, "", history=history))
    finally:
        runtime.close()


@pytest.mark.skipif(not os.environ.get("AI_NATIVE_CONTEXT_LIVE_MODEL"), reason="opt-in live local context allocation")
def test_live_local_context_sizes_are_applied_to_loaded_model(tmp_path):
    from ai_native_intents import ModelRequest

    local = OllamaModelProvider(model=os.environ["AI_NATIVE_CONTEXT_LIVE_MODEL"],
                               max_output_tokens=128, timeout_seconds=90)
    provider = ModelProviderSwitch(local)
    runtime = WorkspaceRuntime(WorkspaceStore(tmp_path / "workspace.db"), provider,
                               None, None, lambda: TaskContext(locale="en"))
    settings = ContextSettings(tmp_path / "context.db", runtime, provider,
                               apply_local=local.apply_context_window)
    try:
        for size in (16384, 32768, 65536):
            settings.configure({"context_tokens": size})
            with urlopen(local.base_url + "/api/ps", timeout=10) as response:
                models = json.load(response)["models"]
            loaded = next(item for item in models if item["name"] == local.model)
            assert loaded["context_length"] == size
            assert provider.respond_chat(ModelRequest("Reply with OK.", "en", {}, {}, ""))
    finally:
        runtime.close()
