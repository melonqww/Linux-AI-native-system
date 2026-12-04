"""Local, loopback-only Ollama transport and model adapter."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener

from .provider import IntentProviderError, IntentProviderUnavailableError
from .semantic import SemanticModelProvider, SemanticProviderError

_MAX_RESPONSE_BYTES: Final = 256 * 1024
_LOOPBACK_HOSTS: Final = frozenset({"127.0.0.1", "::1", "localhost"})

# Backward-compatible public name used by existing local clients.
OllamaProviderError = SemanticProviderError


class OllamaUnavailableError(IntentProviderUnavailableError):
    """Raised when the loopback Ollama service cannot be reached in time."""


@dataclass(frozen=True)
class OllamaHealth:
    available: bool
    model: str
    model_present: bool
    version: str | None = None
    reason: str | None = None


class OllamaModelProvider(SemanticModelProvider):
    @staticmethod
    def _base_url(value: str) -> str:
        if not isinstance(value, str):
            raise TypeError("base_url must be a string")
        parsed = urlsplit(value.strip())
        if (
            parsed.scheme != "http"
            or parsed.hostname not in _LOOPBACK_HOSTS
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
            or parsed.path not in {"", "/"}
        ):
            raise ValueError(
                "Model base_url must be a credential-free loopback HTTP origin"
            )
        try:
            port = parsed.port
        except ValueError as error:
            raise ValueError("Model base_url has an invalid port") from error
        if port is None:
            raise ValueError("Model base_url must include a port")
        host = f"[{parsed.hostname}]" if ":" in parsed.hostname else parsed.hostname
        return f"http://{host}:{port}"

    def __init__(
        self,
        *,
        model: str = "qwen3.5:2b",
        base_url: str = "http://127.0.0.1:11434",
        timeout_seconds: float = 45.0,
        context_tokens: int = 8_192,
        max_output_tokens: int = 768,
        keep_alive: str = "10m",
    ) -> None:
        self.base_url = self._base_url(base_url)
        self.model = self._bounded_text(model, "model", maximum=200)
        if not 1 <= timeout_seconds <= 300:
            raise ValueError("timeout_seconds must be between 1 and 300")
        if not 1_024 <= context_tokens <= 65_536:
            raise ValueError("context_tokens must be between 1024 and 65536")
        if not 128 <= max_output_tokens <= 4_096:
            raise ValueError("max_output_tokens must be between 128 and 4096")
        self.timeout_seconds = float(timeout_seconds)
        self.context_tokens = context_tokens
        self.max_output_tokens = max_output_tokens
        self.keep_alive = self._bounded_text(keep_alive, "keep_alive", maximum=32)

    def apply_context_window(self, tokens: int) -> None:
        """Preload the selected model with a new context window, without a prompt."""
        if type(tokens) is not int or tokens not in {16384, 32768, 65536}:
            raise ValueError("invalid_context_tokens")
        result = self._json_request(
            "POST", "/api/generate",
            {"model": self.model, "prompt": "", "stream": False,
             "keep_alive": self.keep_alive, "options": {"num_ctx": tokens}},
        )
        if result.get("done") is not True:
            raise OllamaProviderError("Ollama model preload did not complete")
        running = self._json_request("GET", "/api/ps", timeout=5.0)
        models = running.get("models")
        aliases = {self.model}
        if ":" not in self.model.rsplit("/", 1)[-1]:
            aliases.add(self.model + ":latest")
        if not isinstance(models, list) or not any(
            isinstance(item, Mapping)
            and (item.get("name") in aliases or item.get("model") in aliases)
            and type(item.get("context_length")) is int
            and item["context_length"] == tokens
            for item in models
        ):
            raise OllamaProviderError("Ollama context window was not verified")

    def installed_models(self) -> list[dict[str, object]]:
        payload = self._json_request("GET", "/api/tags", timeout=2.0)
        models = payload.get("models")
        if not isinstance(models, list) or len(models) > 64:
            raise OllamaProviderError("Ollama model list has an invalid shape")
        result = []
        seen = set()
        for item in models:
            if not isinstance(item, Mapping):
                raise OllamaProviderError("Ollama model entry has an invalid shape")
            name = self._bounded_text(item.get("name"), "model", maximum=200)
            digest = item.get("digest")
            size = item.get("size")
            if not isinstance(digest, str) or not digest or len(digest) > 200:
                raise OllamaProviderError("Ollama model digest has an invalid shape")
            if type(size) is not int or size < 0:
                raise OllamaProviderError("Ollama model size has an invalid shape")
            if name in seen:
                continue
            seen.add(name)
            result.append({"name": name, "size_bytes": size, "digest": digest})
        return result

    def supports_completion(self, model: str) -> bool:
        name = self._bounded_text(model, "model", maximum=200)
        payload = self._json_request("POST", "/api/show", {"model": name}, timeout=2.0)
        capabilities = payload.get("capabilities")
        return isinstance(capabilities, list) and "completion" in capabilities

    def health(self) -> OllamaHealth:
        try:
            health_timeout = min(self.timeout_seconds, 2.0)
            version_payload = self._json_request(
                "GET", "/api/version", timeout=health_timeout
            )
            tags_payload = self._json_request(
                "GET", "/api/tags", timeout=health_timeout
            )
            version = version_payload.get("version")
            models = tags_payload.get("models")
            if not isinstance(version, str) or not isinstance(models, list):
                raise OllamaProviderError("Ollama health response has an invalid shape")
            names = {
                name
                for item in models
                if isinstance(item, Mapping)
                for name in (item.get("name"), item.get("model"))
                if isinstance(name, str)
            }
            present = self.model in names
            return OllamaHealth(
                available=present,
                model=self.model,
                model_present=present,
                version=version,
                reason=None if present else "model_not_installed",
            )
        except IntentProviderError as error:
            return OllamaHealth(
                available=False,
                model=self.model,
                model_present=False,
                reason=str(error),
            )

    def _chat(self, payload):
        return self._json_request("POST", "/api/chat", payload)

    def _json_request(
        self,
        method: str,
        path: str,
        payload: Mapping[str, object] | None = None,
        *,
        timeout: float | None = None,
    ) -> Mapping[str, object]:
        data = None
        headers = {"Accept": "application/json"}
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = Request(
            f"{self.base_url}{path}", data=data, headers=headers, method=method
        )
        try:
            with _open_loopback(request, timeout or self.timeout_seconds) as response:
                declared_length = response.headers.get("Content-Length")
                if declared_length is not None:
                    try:
                        if int(declared_length) > _MAX_RESPONSE_BYTES:
                            raise OllamaProviderError("Ollama response is too large")
                    except ValueError as error:
                        raise OllamaProviderError(
                            "Ollama response has invalid content length"
                        ) from error
                body = response.read(_MAX_RESPONSE_BYTES + 1)
        except (HTTPError, URLError, TimeoutError, OSError) as error:
            raise OllamaUnavailableError(
                f"Ollama request failed: {type(error).__name__}"
            ) from error
        if len(body) > _MAX_RESPONSE_BYTES:
            raise OllamaProviderError("Ollama response is too large")
        try:
            parsed = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise OllamaProviderError("Ollama returned invalid JSON") from error
        if not isinstance(parsed, Mapping):
            raise OllamaProviderError("Ollama response must be an object")
        return parsed


def _open_loopback(request: Request, timeout: float):
    """Bypass environment/system proxies so local prompts cannot leave the machine."""
    return build_opener(ProxyHandler({})).open(request, timeout=timeout)
