"""Provider-neutral model interface (typed proposals, strict errors).

One ``ProviderAdapter`` shape covers every backend: Meta Muse
Spark (reusing :mod:`chimera.llm`), local Ollama (OpenAI-compatible
endpoint verified against the official docs 2026-12-05), any
OpenAI-compatible base, and labeled fakes for tests. Anthropic and
Google adapters were considered and NOT built: distinct protocols
needing their own verification, with no authorized live use.

No adapter invents model identifiers: the model string always comes
from explicit configuration, and requests/redacted errors never
carry credentials except inside the Authorization header.
"""

from __future__ import annotations

import json
import time
import urllib.parse
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional

from chimera import llm as llm_module


class ProviderError(Exception):
    """A model call failed deterministically (typed by cause)."""


class ProviderTimeoutError(ProviderError):
    pass


class ProviderMalformedError(ProviderError):
    """The provider answered, but the answer is unusable."""


class ProviderUnavailableError(ProviderError):
    pass


@dataclass(frozen=True)
class ProposalRequest:
    messages: tuple
    max_tokens: int = 1024
    timeout: float = 60.0
    json_mode: bool = True

    def __post_init__(self) -> None:
        if not self.messages or not isinstance(self.messages, tuple):
            raise ProviderError("messages must be a non-empty tuple")
        for message in self.messages:
            if not isinstance(message, Mapping):
                raise ProviderError("each message must be an object")
            if message.get("role") not in ("system", "user",
                                           "assistant"):
                raise ProviderError(
                    f"bad message role {message.get('role')!r}")
            if not isinstance(message.get("content"), str):
                raise ProviderError("message content must be text")
        if not isinstance(self.max_tokens, int) \
                or not 1 <= self.max_tokens <= 128000:
            raise ProviderError("max_tokens out of range 1..128000")
        if not 1.0 <= float(self.timeout) <= 600.0:
            raise ProviderError("timeout out of range 1..600s")


@dataclass(frozen=True)
class Proposal:
    text: str
    parsed: Optional[Dict[str, Any]]
    provider: str
    model: str
    prompt_tokens: Optional[int] = None
    completion_tokens: Optional[int] = None
    latency_ms: int = 0
    attempts: int = 1


class ProviderAdapter:
    """Typed provider contract. Subclasses implement propose()."""

    name = "base"
    model = "?"

    def features(self) -> Dict[str, Any]:
        return {"json_mode": True, "chat": True}

    def propose(self, request: ProposalRequest) -> Proposal:
        raise NotImplementedError


class MetaAdapter(ProviderAdapter):
    """Muse Spark through the shared :mod:`chimera.llm` client."""

    name = "meta"

    def __init__(self, client: Any) -> None:
        self._client = client
        self.model = getattr(client, "model", "?")

    def propose(self, request: ProposalRequest) -> Proposal:
        try:
            result = self._client.chat(
                list(request.messages),
                max_tokens=request.max_tokens, temperature=0.0,
                json_mode=request.json_mode,
                timeout=request.timeout)
        except llm_module.LLMTimeoutError as exc:
            raise ProviderTimeoutError(str(exc)) from None
        except llm_module.LLMResponseError as exc:
            raise ProviderMalformedError(str(exc)) from None
        except llm_module.MissingAPIKeyError as exc:
            raise ProviderUnavailableError(str(exc)) from None
        except llm_module.LLMError as exc:
            raise ProviderUnavailableError(str(exc)) from None
        return Proposal(
            text=result.text, parsed=result.parsed,
            provider=self.name, model=result.model,
            prompt_tokens=result.prompt_tokens,
            completion_tokens=result.completion_tokens,
            latency_ms=result.latency_ms, attempts=result.attempts)


def _loopback_only(url: str, what: str) -> str:
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    if host not in ("127.0.0.1", "::1", "localhost"):
        raise ProviderError(
            f"{what} refuses non-loopback base {url!r}: local "
            f"models stay local")
    return url.rstrip("/")


class OllamaAdapter(ProviderAdapter):
    """Local Ollama via its OpenAI-compatible chat endpoint.

    Loopback-only (a remote base is refused, not warned about);
    the bearer value is required by the shape but ignored by a
    local server, so no credential ever travels.
    """

    name = "ollama"
    DEFAULT_BASE = "http://127.0.0.1:11434/v1"

    def __init__(self, model: str, *,
                 api_base: str = DEFAULT_BASE,
                 transport: Any = None,
                 max_retries: int = 0) -> None:
        if not isinstance(model, str) or not model.strip():
            raise ProviderError("ollama needs an explicit model name")
        self.model = model.strip()
        self._client = llm_module.MetaModelClient(
            api_key="ollama", api_base=_loopback_only(api_base, "ollama"),
            model=self.model, transport=transport,
            max_retries=max_retries)

    def propose(self, request: ProposalRequest) -> Proposal:
        try:
            result = self._client.chat(
                list(request.messages),
                max_tokens=request.max_tokens, temperature=0.0,
                json_mode=request.json_mode,
                timeout=request.timeout)
        except llm_module.LLMTimeoutError as exc:
            raise ProviderTimeoutError(str(exc)) from None
        except llm_module.LLMResponseError as exc:
            raise ProviderMalformedError(str(exc)) from None
        except llm_module.LLMError as exc:
            raise ProviderUnavailableError(str(exc)) from None
        return Proposal(
            text=result.text, parsed=result.parsed,
            provider=self.name, model=result.model,
            prompt_tokens=result.prompt_tokens,
            completion_tokens=result.completion_tokens,
            latency_ms=result.latency_ms, attempts=result.attempts)


class OpenAICompatAdapter(ProviderAdapter):
    """Any OpenAI-compatible Chat Completions base (explicit config).

    The model string and base URL come from the operator, never from
    defaults or guesses. Keys travel only in the Authorization
    header (proved by FakeTransport request inspection in tests).
    """

    name = "openai-compat"

    def __init__(self, *, api_key: str, api_base: str, model: str,
                 transport: Any = None,
                 max_retries: int = 0) -> None:
        if not isinstance(model, str) or not model.strip():
            raise ProviderError("explicit model name required")
        self.model = model.strip()
        self._client = llm_module.MetaModelClient(
            api_key=api_key, api_base=api_base, model=self.model,
            transport=transport, max_retries=max_retries)

    def propose(self, request: ProposalRequest) -> Proposal:
        try:
            result = self._client.chat(
                list(request.messages),
                max_tokens=request.max_tokens, temperature=0.0,
                json_mode=request.json_mode,
                timeout=request.timeout)
        except llm_module.LLMTimeoutError as exc:
            raise ProviderTimeoutError(str(exc)) from None
        except llm_module.LLMResponseError as exc:
            raise ProviderMalformedError(str(exc)) from None
        except llm_module.LLMError as exc:
            raise ProviderUnavailableError(str(exc)) from None
        return Proposal(
            text=result.text, parsed=result.parsed,
            provider=self.name, model=result.model,
            prompt_tokens=result.prompt_tokens,
            completion_tokens=result.completion_tokens,
            latency_ms=result.latency_ms, attempts=result.attempts)


@dataclass
class FakeProvider(ProviderAdapter):
    """Labeled scripted provider: the test double with a name.

    ``script`` items are text (returned as the proposal), dicts
    (JSON-encoded), or exception instances (raised). The last item
    repeats. Every request is recorded with its index, so tests can
    prove exact call counts and redacted context.
    """

    name: str = "fake/demo"
    model: str = "fake-1"
    script: List[Any] = field(default_factory=lambda: ["{}"])
    latency_ms: int = 0
    prompt_tokens: int = 10
    completion_tokens: int = 5

    def __post_init__(self) -> None:
        if not self.script:
            raise ProviderError("fake script must not be empty")
        self.calls: List[ProposalRequest] = []

    def propose(self, request: ProposalRequest) -> Proposal:
        self.calls.append(request)
        if self.latency_ms > 0:
            time.sleep(self.latency_ms / 1000.0)
        item = self.script[min(len(self.calls) - 1,
                               len(self.script) - 1)]
        if isinstance(item, Exception):
            raise item
        text = item if isinstance(item, str) else json.dumps(item)
        return Proposal(
            text=text,
            parsed=llm_module.extract_json_object(text),
            provider=self.name, model=self.model,
            prompt_tokens=self.prompt_tokens,
            completion_tokens=self.completion_tokens,
            latency_ms=self.latency_ms, attempts=1)


def available_providers() -> tuple:
    """Provider ids Nexus can construct (docs-verified only)."""
    return ("meta", "ollama", "openai-compat", "fake/demo")
