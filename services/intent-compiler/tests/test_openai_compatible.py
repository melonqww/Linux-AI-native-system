import io
import json
import unittest
from urllib.error import HTTPError

from ai_native_intents import (
    ModelTurnKind,
    OpenAICompatibleModelProvider,
    OpenAICompatibleProviderError,
    OpenAICompatibleUnavailableError,
    normalize_api_base_url,
)
from ai_native_turns import TurnRequest
from test_ollama_provider import model_request


class FakeResponse:
    def __init__(self, data):
        self.body = io.BytesIO(json.dumps(data).encode())
        self.headers = {}

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def read(self, size=-1):
        return self.body.read(size)


def chat(content=None, tool_calls=None):
    return {
        "choices": [
            {
                "message": {
                    "role": "assistant",
                    "content": content,
                    "tool_calls": tool_calls,
                }
            }
        ]
    }


def call(name, arguments):
    return {
        "type": "function",
        "id": "call_1",
        "function": {"name": name, "arguments": json.dumps(arguments)},
    }


class FakeTransport:
    def __init__(self, *answers):
        self.answers, self.requests = list(answers), []

    def __call__(self, request, timeout):
        self.requests.append((request, timeout))
        result = self.answers.pop(0)
        if isinstance(result, Exception):
            raise result
        return FakeResponse(result)


def provider(transport):
    return OpenAICompatibleModelProvider(
        model="mock-model",
        base_url="https://example.test/v1",
        api_key="fake-test-key",
        transport=transport,
    )


class ApiProviderTests(unittest.TestCase):
    def test_urls_reject_secrets_and_insecure_remote(self):
        self.assertEqual(
            normalize_api_base_url("https://EXAMPLE.test/v1/"),
            "https://example.test/v1",
        )
        self.assertEqual(
            normalize_api_base_url("http://127.0.0.1:8080/v1"),
            "http://127.0.0.1:8080/v1",
        )
        for value in (
            "http://example.test/v1",
            "https://u:p@example.test/v1",
            "https://example.test/v1?key=x",
            "file:///tmp",
            "https://example.test/a\r\nX:1",
        ):
            with self.subTest(value=value), self.assertRaises(ValueError):
                normalize_api_base_url(value)

    def test_list_models_and_health(self):
        transport = FakeTransport(
            {"data": [{"id": "mock-model"}, {"id": "mock-model"}, {"id": "other"}]},
            {"data": [{"id": "mock-model"}]},
        )
        client = provider(transport)
        self.assertEqual(client.list_models(), [{"id": "mock-model"}, {"id": "other"}])
        self.assertTrue(client.health().available)
        request = transport.requests[0][0]
        self.assertEqual(request.full_url, "https://example.test/v1/models")
        self.assertEqual(request.get_header("Authorization"), "Bearer fake-test-key")
        self.assertNotIn("fake-test-key", request.full_url)
        self.assertNotIn("fake-test-key", repr(client))

    def test_chat_classify_summary_and_composition(self):
        transport = FakeTransport(
            chat(json.dumps({"kind": "chat", "language": "en", "confidence": 1})),
            chat("Hello"),
            chat('{"choice":0}'),
            chat('{"conversation_reply":"Hello again"}'),
        )
        client = provider(transport)
        self.assertEqual(
            client.classify_turn(TurnRequest("hello", "en", ()))["kind"], "chat"
        )
        self.assertEqual(client.respond_chat(model_request("hello")), "Hello")
        self.assertIn(
            "2",
            client.summarize_result(
                {"state": "completed", "found_items": 2}, locale="en"
            ),
        )
        self.assertEqual(
            client.compose_conversation(model_request("hi"), system_result="done"),
            "Hello again",
        )
        wires = [json.loads(r.data) for r, _ in transport.requests]
        for wire in wires:
            self.assertIn("Current local date:", wire["messages"][0]["content"])
            self.assertIn("Current UTC date and time:", wire["messages"][0]["content"])
            self.assertIn("CURRENT user message", wire["messages"][0]["content"])
        self.assertEqual(wires[0]["response_format"], {"type": "json_object"})
        self.assertEqual(wires[2]["response_format"], {"type": "json_object"})
        self.assertNotIn("options", wires[0])
        self.assertNotIn("tools", wires[1])
        self.assertTrue(
            all(r.full_url.endswith("/chat/completions") for r, _ in transport.requests)
        )
        self.assertTrue(
            all("fake-test-key" not in r.data.decode() for r, _ in transport.requests)
        )

    def test_route_compile_tools_and_argument_review(self):
        proposal = chat(
            "",
            [
                call(
                    "search_documents",
                    {
                        "mode": "content",
                        "text": "математика",
                        "content_match": "exact_phrase",
                        "extensions": ["pdf"],
                        "confidence": 0.9,
                    },
                )
            ],
        )
        review = chat('{"classification":"topic"}')
        transport = FakeTransport(proposal, review, proposal, review)
        client = provider(transport)
        turn = client.route(model_request())
        self.assertEqual(turn.kind, ModelTurnKind.ACTION)
        self.assertEqual(
            turn.intent_payload["operations"][0]["arguments"]["content_match"],
            "semantic",
        )
        compiled = client.compile(model_request())
        self.assertEqual(
            compiled["operations"][0]["arguments"]["content_match"], "semantic"
        )
        wire = json.loads(transport.requests[0][0].data)
        self.assertEqual(wire["tools"][0]["type"], "function")
        self.assertEqual(wire["tools"][0]["function"]["parameters"]["type"], "object")
        self.assertEqual(
            json.loads(transport.requests[1][0].data)["response_format"],
            {"type": "json_object"},
        )

    def test_errors_safe_and_malformed_function_arguments(self):
        for status, code in [
            (400, "api_request_rejected"),
            (401, "api_authentication_failed"),
            (429, "api_rate_limited"),
            (302, "api_http_error"),
        ]:
            failure = HTTPError(
                "https://example.test", status, "secret echoed by provider", {}, None
            )
            with (
                self.subTest(status=status),
                self.assertRaises(OpenAICompatibleUnavailableError) as caught,
            ):
                provider(FakeTransport(failure)).list_models()
            self.assertEqual(caught.exception.code, code)
            self.assertNotIn("secret", str(caught.exception))
        with self.assertRaises(OpenAICompatibleUnavailableError) as caught:
            provider(FakeTransport(TimeoutError())).list_models()
        self.assertEqual(caught.exception.code, "api_timeout")
        malformed = call("search_documents", {})
        malformed["function"]["arguments"] = "{bad"
        with self.assertRaises(OpenAICompatibleProviderError) as caught:
            provider(FakeTransport(chat("", [malformed]))).route(model_request())
        self.assertEqual(caught.exception.code, "api_invalid_response")

    def test_oversized_and_bad_model_catalog(self):
        with self.assertRaises(OpenAICompatibleProviderError):
            provider(FakeTransport({"data": [{"id": "x"}] * 2001})).list_models()

        class BigResponse(FakeResponse):
            def __init__(self):
                self.headers = {"Content-Length": str(2 * 1024 * 1024 + 1)}

        with self.assertRaises(OpenAICompatibleProviderError) as caught:
            provider(lambda request, timeout: BigResponse()).list_models()
        self.assertEqual(caught.exception.code, "api_response_too_large")


if __name__ == "__main__":
    unittest.main()
