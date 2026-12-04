"""OpenAI-compatible chat-completions transport for the shared semantic stages."""

from __future__ import annotations

import ipaddress
import json
import ssl
from collections.abc import Mapping
from dataclasses import dataclass
from functools import wraps
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from .provider import IntentProviderResponseError, IntentProviderUnavailableError
from .semantic import SemanticModelProvider, SemanticProviderError

_MAX_BYTES = 2 * 1024 * 1024


class OpenAICompatibleProviderError(IntentProviderResponseError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class OpenAICompatibleUnavailableError(IntentProviderUnavailableError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class OpenAICompatibleHealth:
    available: bool
    model: str
    model_present: bool
    reason: str | None = None


def normalize_api_base_url(value: str) -> str:
    if not isinstance(value, str) or not value or len(value) > 2048:
        raise ValueError("invalid API base URL")
    if any(ord(c) < 33 or ord(c) == 127 for c in value) or "\\" in value:
        raise ValueError("invalid API base URL")
    try:
        parsed = urlsplit(value)
        host = parsed.hostname
        if (
            parsed.scheme not in ("http", "https")
            or not host
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
            or "%" in host
        ):
            raise ValueError()
        port = parsed.port
        if port is not None and not 1 <= port <= 65535:
            raise ValueError()
        host = host.encode("idna").decode("ascii")
        if parsed.scheme == "http":
            try:
                loopback = ipaddress.ip_address(host).is_loopback
            except ValueError:
                loopback = host == "localhost"
            if not loopback:
                raise ValueError()
        authority = (f"[{host}]" if ":" in host else host) + (
            f":{port}" if port else ""
        )
        return urlunsplit((parsed.scheme, authority, parsed.path.rstrip("/"), "", ""))
    except (ValueError, UnicodeError):
        raise ValueError("invalid API base URL") from None


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _open_api(request: Request, timeout: float):
    return build_opener(ProxyHandler({}), _NoRedirect()).open(request, timeout=timeout)


def _semantic_call(method):
    @wraps(method)
    def invoke(self, *args, **kwargs):
        try:
            return method(self, *args, **kwargs)
        except SemanticProviderError:
            raise OpenAICompatibleProviderError("api_invalid_response") from None

    return invoke


class OpenAICompatibleModelProvider(SemanticModelProvider):
    """An API key stays in memory and is sent only in the Authorization header."""

    def __init__(
        self,
        *,
        model: str,
        base_url: str,
        api_key: str,
        timeout_seconds: float = 45.0,
        context_tokens: int = 8192,
        max_output_tokens: int = 768,
        transport=None,
    ):
        self.base_url = normalize_api_base_url(base_url)
        self.model = self._bounded_text(model, "model", maximum=200)
        if (
            not isinstance(api_key, str)
            or not api_key
            or len(api_key) > 4096
            or any(ord(c) < 33 or ord(c) > 126 for c in api_key)
        ):
            raise ValueError("invalid API key")
        if (
            not 1 <= timeout_seconds <= 300
            or not 1024 <= context_tokens <= 65536
            or not 128 <= max_output_tokens <= 4096
        ):
            raise ValueError("invalid model limits")
        self.__api_key = api_key
        self.timeout_seconds = float(timeout_seconds)
        self.context_tokens = context_tokens
        self.max_output_tokens = max_output_tokens
        self.keep_alive = ""
        self._transport = transport or _open_api

    @_semantic_call
    def compile(self, request):
        return super().compile(request)

    @_semantic_call
    def classify_turn(self, request):
        return super().classify_turn(request)

    @_semantic_call
    def respond_chat(self, request):
        return super().respond_chat(request)

    @_semantic_call
    def route(self, request):
        return super().route(request)

    @_semantic_call
    def summarize_result(self, facts, *, locale):
        return super().summarize_result(facts, locale=locale)

    @_semantic_call
    def compose_conversation(self, request, *, system_result):
        return super().compose_conversation(request, system_result=system_result)

    def list_models(self):
        result = self._request("GET", "/models")
        data = result.get("data")
        if not isinstance(data, list) or len(data) > 2000:
            raise OpenAICompatibleProviderError("api_invalid_response")
        models, seen = [], set()
        for item in data:
            if not isinstance(item, Mapping):
                raise OpenAICompatibleProviderError("api_invalid_response")
            identifier = item.get("id")
            if (
                not isinstance(identifier, str)
                or not identifier
                or len(identifier) > 200
                or any(ord(c) < 32 for c in identifier)
            ):
                raise OpenAICompatibleProviderError("api_invalid_response")
            if identifier not in seen:
                seen.add(identifier)
                models.append({"id": identifier})
        return models

    def health(self):
        try:
            present = self.model in {item["id"] for item in self.list_models()}
            return OpenAICompatibleHealth(
                present, self.model, present, None if present else "api_model_not_found"
            )
        except (
            OpenAICompatibleProviderError,
            OpenAICompatibleUnavailableError,
        ) as error:
            return OpenAICompatibleHealth(False, self.model, False, error.code)

    def _request(self, method, path, payload=None):
        data = (
            None
            if payload is None
            else json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode(
                "utf-8"
            )
        )
        headers = {
            "Accept": "application/json",
            "Authorization": "Bearer " + self.__api_key,
        }
        if data is not None:
            headers["Content-Type"] = "application/json"
        request = Request(
            self.base_url + path, data=data, headers=headers, method=method
        )
        try:
            with self._transport(request, self.timeout_seconds) as response:
                length = response.headers.get("Content-Length")
                if length is not None:
                    try:
                        if int(length) < 0 or int(length) > _MAX_BYTES:
                            raise OpenAICompatibleProviderError(
                                "api_response_too_large"
                            )
                    except ValueError:
                        raise OpenAICompatibleProviderError(
                            "api_invalid_response"
                        ) from None
                raw = response.read(_MAX_BYTES + 1)
        except HTTPError as error:
            status = error.code
            code = {
                400: "api_request_rejected",
                422: "api_request_rejected",
                401: "api_authentication_failed",
                403: "api_authentication_failed",
                429: "api_rate_limited",
            }.get(status, "api_http_error")
            raise OpenAICompatibleUnavailableError(code) from None
        except TimeoutError:
            raise OpenAICompatibleUnavailableError("api_timeout") from None
        except URLError as error:
            if isinstance(error.reason, TimeoutError):
                code = "api_timeout"
            elif isinstance(error.reason, ssl.SSLCertVerificationError):
                code = "api_tls_verification_failed"
            else:
                code = "api_unavailable"
            raise OpenAICompatibleUnavailableError(code) from None
        except ssl.SSLCertVerificationError:
            raise OpenAICompatibleUnavailableError(
                "api_tls_verification_failed"
            ) from None
        except OSError:
            raise OpenAICompatibleUnavailableError("api_unavailable") from None
        if len(raw) > _MAX_BYTES:
            raise OpenAICompatibleProviderError("api_response_too_large")
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except (UnicodeError, json.JSONDecodeError):
            raise OpenAICompatibleProviderError("api_invalid_response") from None
        if not isinstance(parsed, Mapping):
            raise OpenAICompatibleProviderError("api_invalid_response")
        return parsed

    def _chat(self, payload):
        if not isinstance(payload, Mapping):
            raise OpenAICompatibleProviderError("api_invalid_request")
        wire = {
            "model": payload["model"],
            "messages": payload["messages"],
            "stream": False,
        }
        options = payload.get("options", {})
        for source, target in (
            ("num_predict", "max_tokens"),
            ("temperature", "temperature"),
            ("top_p", "top_p"),
            ("seed", "seed"),
        ):
            if source in options:
                wire[target] = options[source]
        if payload.get("tools"):
            wire["tools"] = payload["tools"]
        if payload.get("format"):
            wire["response_format"] = {"type": "json_object"}
        result = self._request("POST", "/chat/completions", wire)
        choices = result.get("choices")
        if (
            not isinstance(choices, list)
            or not choices
            or not isinstance(choices[0], Mapping)
        ):
            raise OpenAICompatibleProviderError("api_invalid_response")
        if choices[0].get("finish_reason") in ("length", "content_filter"):
            raise OpenAICompatibleProviderError("api_incomplete_response")
        message = choices[0].get("message")
        if not isinstance(message, Mapping):
            raise OpenAICompatibleProviderError("api_invalid_response")
        message = dict(message)
        calls = message.get("tool_calls")
        if calls is not None:
            if not isinstance(calls, list) or len(calls) > 12:
                raise OpenAICompatibleProviderError("api_invalid_response")
            converted = []
            for call in calls:
                if (
                    not isinstance(call, Mapping)
                    or call.get("type") != "function"
                    or not isinstance(call.get("function"), Mapping)
                ):
                    raise OpenAICompatibleProviderError("api_invalid_response")
                function = dict(call["function"])
                arguments = function.get("arguments")
                if isinstance(arguments, str):
                    try:
                        arguments = json.loads(arguments)
                    except json.JSONDecodeError:
                        raise OpenAICompatibleProviderError(
                            "api_invalid_response"
                        ) from None
                if not isinstance(arguments, Mapping):
                    raise OpenAICompatibleProviderError("api_invalid_response")
                function["arguments"] = dict(arguments)
                converted.append({"function": function})
            message["tool_calls"] = converted
        return {"message": message}
