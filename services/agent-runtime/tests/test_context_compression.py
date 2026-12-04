import io
import json
import os
import threading
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from ai_native_intents import (
    ModelRequest,
    OllamaModelProvider,
    OpenAICompatibleModelProvider,
    TaskContext,
)
from ai_native_linux.api_models import ModelProviderSwitch
from ai_native_linux.context_settings import ContextSettings
from ai_native_linux.routing import RuntimeRouter
from ai_native_permissions import TransportContext
from ai_native_query.runtime import QueryRuntimeApplication
from ai_native_workspace import WorkspaceBusyError, WorkspaceRuntime, WorkspaceStore
from ai_native_workspace.context_memory import (
    CompressionError,
    build_memory,
    render_memory,
)
from ai_native_workspace.contracts import MessageKind, MessageRole


def setup_workspace(tmp_path):
    provider = ModelProviderSwitch(OllamaModelProvider())
    provider.local.select_context_memory = Mock(side_effect=lambda entries: [False] * len(entries))
    store = WorkspaceStore(tmp_path / 'chat.db')
    runtime = WorkspaceRuntime(store, provider, None, None, lambda: TaskContext(locale='en'))
    settings = ContextSettings(tmp_path / 'settings.db', runtime, provider, usage_provider=runtime.context_usage)
    app = QueryRuntimeApplication(None, workspace_controller=runtime, context_settings=settings)
    return provider, store, runtime, settings, RuntimeRouter(app)


def seed(store):
    store.append_message(MessageRole.USER, MessageKind.CONVERSATION, 'Never install applications without my confirmation.')
    for i in range(16):
        store.append_message(MessageRole.ASSISTANT, MessageKind.CONVERSATION,
                             f'Background discussion {i}. ' + 'A layout was discussed without a decision. ' * 35)
    for i in range(6):
        store.append_message(MessageRole.USER, MessageKind.CONVERSATION, f'Recent message {i}')


def finish(runtime, timeout=5):
    deadline = time.monotonic() + timeout
    while runtime.compression_status()['state'] == 'running':
        assert time.monotonic() < deadline
        time.sleep(.01)
    return runtime.compression_status()


def test_authenticated_async_compression_blocks_model_changes_and_submission(tmp_path):
    provider, store, runtime, settings, router = setup_workspace(tmp_path)
    seed(store)
    before_messages = store.context_messages()
    settings.check_request({'messages': [{'role': 'user', 'content': 'old context ' * 1800}],
                            'options': {'num_predict': 768}})
    entered, release = threading.Event(), threading.Event()
    def select(entries):
        entered.set()
        assert release.wait(5)
        return [False] * len(entries)
    provider.local.select_context_memory.side_effect = select
    try:
        assert RuntimeRouter(router.application, allow_r1=False).dispatch('POST', '/v1/workspace/context/compress', {}).status == 403
        response = router.dispatch('POST', '/v1/workspace/context/compress', {})
        assert response.status == 202
        assert entered.wait(3)
        assert settings.status()['compression']['state'] == 'running'
        assert router.dispatch('POST', '/v1/workspace/context/compress', {}).status == 409
        with pytest.raises(WorkspaceBusyError):
            runtime.submit('Hello', transport_context=TransportContext.internal())
        with pytest.raises(WorkspaceBusyError):
            settings.configure({'context_tokens': 16384})
        with pytest.raises(WorkspaceBusyError), runtime.model_session():
            pass
        release.set()
        status = finish(runtime)
        assert status['state'] == 'completed'
        assert status['after_tokens'] < status['before_tokens']
        assert not runtime.is_busy()
        assert store.context_messages() == before_messages
        memory = store.context_memory()
        assert memory['revision'] == 1
        assert 'Never install' in render_memory(memory['records'])
        projected = runtime._conversation_history(None)
        assert 'HISTORICAL CONVERSATION MEMORY' in projected[0].content
        assert [m.content for m in projected[-6:]] == [f'Recent message {i}' for i in range(6)]
        assert WorkspaceStore(store.database).context_memory() == memory
        settings.configure({'context_tokens': 16384})
    finally:
        release.set()
        runtime.close()


def test_failed_selection_preserves_previous_memory_and_unlocks(tmp_path):
    provider, store, runtime, settings, _router = setup_workspace(tmp_path)
    seed(store)
    try:
        runtime.compress_context()
        assert finish(runtime)['state'] == 'completed'
        original = store.context_memory()
        for _ in range(8):
            store.append_message(MessageRole.ASSISTANT, MessageKind.CONVERSATION, 'More background without a decision. ' * 8)
        provider.local.select_context_memory.side_effect = lambda entries: [True]  # wrong length
        runtime.compress_context()
        assert finish(runtime)['state'] == 'failed'
        assert store.context_memory() == original
        assert not runtime.is_busy()
        settings.configure({'context_tokens': 65536})
    finally:
        runtime.close()


def test_auto_compression_starts_only_between_turns(tmp_path):
    _provider, store, runtime, _, _ = setup_workspace(tmp_path)
    seed(store)
    try:
        current = store.append_message(MessageRole.USER, MessageKind.CONVERSATION, 'Current turn')
        store.create_run(current.message_id)
        runtime._maybe_compress_context(current.message_id)
        assert runtime.compression_status()['state'] == 'completed'
        assert current.message_id not in store.context_memory()['covered']
        assert not runtime._model_sessions
    finally:
        runtime.close()


def test_long_user_prohibition_is_retained_even_when_model_skips_everything():
    text = 'Earlier background was discussed. ' * 10 + 'Do not push changes without my confirmation.'
    messages = [SimpleNamespace(message_id='a', role=MessageRole.USER, kind=MessageKind.CONVERSATION, content=text)]
    messages += [SimpleNamespace(message_id=str(i), role=MessageRole.USER, kind=MessageKind.CONVERSATION, content='recent') for i in range(6)]
    memory = build_memory(messages, {'records': [], 'covered': []}, lambda entries: [False] * len(entries))
    assert [r['quote'] for r in memory['records']] == ['Do not push changes without my confirmation.']
    with pytest.raises(CompressionError):
        build_memory(messages, {'records': [], 'covered': []}, lambda entries: ['true'] * len(entries))


def test_protected_memory_overflow_is_rejected_without_mutating_previous():
    previous = {'records': [], 'covered': []}
    messages = [SimpleNamespace(message_id=str(i), role=MessageRole.USER,
                                kind=MessageKind.CONVERSATION, content=f'Never delete protected item {i}.')
                for i in range(70)]
    with pytest.raises(CompressionError, match='context_memory_full'):
        build_memory(messages, previous, lambda entries: [False] * len(entries))
    assert previous == {'records': [], 'covered': []}


def test_few_messages_are_a_noop_without_losing_chat(tmp_path):
    _, store, runtime, _, _ = setup_workspace(tmp_path)
    store.append_message(MessageRole.USER, MessageKind.CONVERSATION, 'Hello')
    try:
        runtime.compress_context()
        assert finish(runtime) == {'state': 'completed', 'error': None, 'changed': False}
        assert not store.context_memory()['covered']
        assert len(store.context_messages()) == 1
    finally:
        runtime.close()


def test_compression_uses_selected_api_model_and_compatible_wire(tmp_path):
    provider, store, runtime, _, _ = setup_workspace(tmp_path)
    seed(store)
    sent = []
    class Response:
        def __init__(self, body):
            self.headers = {}
            self.body = io.BytesIO(json.dumps(body).encode())
        def __enter__(self):
            return self
        def __exit__(self, *_):
            return False
        def read(self, size):
            return self.body.read(size)
    def transport(request, timeout):
        payload = json.loads(request.data)
        sent.append(payload)
        entries = json.loads(payload['messages'][-1]['content'])
        return Response({'choices': [{'finish_reason': 'stop', 'message': {
            'role': 'assistant', 'content': json.dumps({'keep': [False] * len(entries)})}}]})
    api = OpenAICompatibleModelProvider(model='selected-api-model', base_url='https://example.com/v1',
                                        api_key='test', transport=transport)
    provider.use_api(lambda: api, 'api:test')
    try:
        runtime.compress_context()
        assert finish(runtime)['state'] == 'completed'
        assert sent and all(payload['model'] == 'selected-api-model' for payload in sent)
        assert all('tools' not in payload and 'num_ctx' not in payload for payload in sent)
        assert all(payload['response_format'] == {'type': 'json_object'} for payload in sent)
        provider.local.select_context_memory.assert_not_called()
        assert 'Never install' in render_memory(store.context_memory()['records'])
    finally:
        runtime.close()


@pytest.mark.parametrize('api', [False, True])
def test_selection_uses_shared_provider_transport_without_tools(api):
    provider = (OpenAICompatibleModelProvider(model='example', base_url='https://example.com/v1', api_key='test')
                if api else OllamaModelProvider())
    provider._chat = Mock(return_value={'message': {'content': json.dumps({'keep': [True, False]})}})
    result = provider.select_context_memory([{'quote': 'Remember the path'}, {'quote': 'Hello'}])
    assert result == [True, False]
    payload = provider._chat.call_args.args[0]
    assert 'tools' not in payload
    assert payload['options']['num_ctx'] == provider.context_tokens
    assert payload['messages'][0]['role'] == 'system'


def test_repeated_compression_and_expiry_do_not_extend_source_retention(tmp_path):
    from datetime import UTC, datetime, timedelta

    _provider, store, runtime, _settings, _ = setup_workspace(tmp_path)
    now = datetime.now(UTC)
    store._now_fn = lambda: now
    seed(store)
    try:
        runtime.compress_context()
        assert finish(runtime)['state'] == 'completed'
        first = store.context_memory()
        for i in range(14):
            store.append_message(MessageRole.ASSISTANT, MessageKind.CONVERSATION,
                                 f'Background {i}. ' + 'An old layout discussion. ' * 20)
        runtime.compress_context()
        assert finish(runtime)['state'] == 'completed'
        second = store.context_memory()
        assert second['revision'] == 2
        assert all(record in second['records'] for record in first['records'])
        assert len(second['covered']) > len(first['covered'])
        before = store.context_memory()
        bad = {'records': [{**second['records'][0], 'quote': 'Fabricated permission'}], 'covered': second['covered']}
        with pytest.raises(ValueError, match='context_invalid_evidence'):
            store.save_context_memory(bad, expected_revision=2)
        assert store.context_memory() == before
        store._now_fn = lambda: now + timedelta(hours=25)
        assert not store.context_memory()['records']
        store.purge_expired()
        assert not store.context_messages()
    finally:
        runtime.close()


@pytest.mark.skipif(not os.environ.get('AI_NATIVE_COMPRESSION_LIVE_MODEL'), reason='explicit live model opt-in')
def test_live_compression_with_selected_ollama_model(tmp_path):
    provider = ModelProviderSwitch(OllamaModelProvider(model=os.environ['AI_NATIVE_COMPRESSION_LIVE_MODEL'],
                                                      timeout_seconds=90, context_tokens=16384))
    store = WorkspaceStore(tmp_path / 'chat.db')
    runtime = WorkspaceRuntime(store, provider, None, None, lambda: TaskContext(locale='en'))
    ContextSettings(tmp_path / 'context.db', runtime, provider, initial_tokens=16384,
                    usage_provider=runtime.context_usage)
    seed(store)
    try:
        runtime.compress_context()
        status = finish(runtime, timeout=240)
        assert status['state'] == 'completed', status
        assert status['after_tokens'] < status['before_tokens']
        assert any('Never install applications' in entry['quote'] for entry in store.context_memory()['records'])
        assert len(store.context_messages()) == 23
        answer = provider.respond_chat(ModelRequest(
            'What was my instruction about installing applications?', 'en', {}, {}, '',
            history=runtime._conversation_history(None)))
        assert 'confirmation' in answer.lower(), answer
    finally:
        runtime.close()
