"""
ARACHNOS — LLM Provider Manager
Supports Groq (primary), OpenAI-compatible endpoints, and optional future local models.
Provides centralized config, timeouts, retries, error normalization, and streaming/non-streaming.
Never silently switches providers or leaks data to an unconfigured provider.
"""

import asyncio
import json
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, AsyncGenerator, Dict, List, Optional

import httpx

from core.config import settings


class LLMProviderError(Exception):
    """Normalized provider error with status code and retryability flag."""

    def __init__(self, provider: str, message: str, status_code: int = 500, retryable: bool = False):
        self.provider = provider
        self.status_code = status_code
        self.retryable = retryable
        super().__init__(f"[{provider}] ({status_code}): {message}")


@dataclass
class LLMResponse:
    content: str
    model: str
    provider: str
    tool_calls: List[Dict[str, Any]] = field(default_factory=list)
    usage: Dict[str, Any] = field(default_factory=dict)


class LLMProvider(ABC):
    name: str

    @abstractmethod
    async def chat(
        self,
        messages: List[Dict[str, Any]],
        model: Optional[str] = None,
        max_tokens: int = 1024,
        tools: Optional[List[Dict[str, Any]]] = None,
        tool_choice: Optional[str] = None,
    ) -> LLMResponse:
        ...

    @abstractmethod
    async def stream(
        self,
        messages: List[Dict[str, Any]],
        model: Optional[str] = None,
        max_tokens: int = 1024,
    ) -> AsyncGenerator[str, None]:
        ...

    @abstractmethod
    async def list_models(self) -> List[str]:
        ...


class OpenAICompatibleProvider(LLMProvider):
    """Async provider for Groq and any OpenAI-compatible Chat Completions API."""

    def __init__(
        self,
        name: str,
        base_url: str,
        api_key_getter,
        default_model_getter,
        timeout: float = 30.0,
        max_retries: int = 2,
    ):
        self.name = name
        self.base_url = base_url.rstrip("/")
        self._get_api_key = api_key_getter
        self._get_default_model = default_model_getter
        self.timeout = timeout
        self.max_retries = max_retries

    def _headers(self) -> Dict[str, str]:
        key = self._get_api_key()
        if not key:
            raise LLMProviderError(self.name, f"{self.name.upper()} API key is not configured.", 401, retryable=False)
        return {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}

    @staticmethod
    def _normalize_http_error(provider: str, status_code: int, body_text: str) -> LLMProviderError:
        msg = body_text[:300]
        try:
            data = json.loads(body_text)
            err = data.get("error")
            if isinstance(err, dict):
                msg = err.get("message", msg)
            elif err:
                msg = str(err)
        except Exception:
            pass
        retryable = status_code in (429, 500, 502, 503, 504)
        return LLMProviderError(provider, msg, status_code=status_code, retryable=retryable)

    async def chat(
        self,
        messages: List[Dict[str, Any]],
        model: Optional[str] = None,
        max_tokens: int = 1024,
        tools: Optional[List[Dict[str, Any]]] = None,
        tool_choice: Optional[str] = None,
    ) -> LLMResponse:
        target_model = model or self._get_default_model()
        payload: Dict[str, Any] = {
            "model": target_model,
            "messages": messages,
            "max_tokens": max_tokens,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = tool_choice or "auto"

        last_err: Optional[LLMProviderError] = None
        for attempt in range(self.max_retries + 1):
            try:
                async with httpx.AsyncClient(timeout=self.timeout) as client:
                    r = await client.post(
                        f"{self.base_url}/chat/completions",
                        headers=self._headers(),
                        json=payload,
                    )
                if r.status_code != 200:
                    err = self._normalize_http_error(self.name, r.status_code, r.text)
                    if err.retryable and attempt < self.max_retries:
                        last_err = err
                        await asyncio.sleep(0.5 * (2 ** attempt))
                        continue
                    raise err

                data = r.json()
                choice = data["choices"][0]["message"]
                return LLMResponse(
                    content=choice.get("content") or "",
                    model=data.get("model", target_model),
                    provider=self.name,
                    tool_calls=choice.get("tool_calls") or [],
                    usage=data.get("usage") or {},
                )
            except LLMProviderError:
                raise
            except (httpx.TimeoutException, httpx.TransportError) as e:
                last_err = LLMProviderError(self.name, f"Network/timeout error: {e}", 503, retryable=True)
                if attempt < self.max_retries:
                    await asyncio.sleep(0.5 * (2 ** attempt))
                    continue
                raise last_err
            except Exception as e:
                raise LLMProviderError(self.name, f"Unexpected error: {e}", 500, retryable=False)

        assert last_err is not None
        raise last_err

    async def stream(
        self,
        messages: List[Dict[str, Any]],
        model: Optional[str] = None,
        max_tokens: int = 1024,
    ) -> AsyncGenerator[str, None]:
        target_model = model or self._get_default_model()
        payload = {
            "model": target_model,
            "messages": messages,
            "max_tokens": max_tokens,
            "stream": True,
        }
        try:
            async with httpx.AsyncClient(timeout=max(self.timeout, 60.0)) as client:
                async with client.stream(
                    "POST",
                    f"{self.base_url}/chat/completions",
                    headers=self._headers(),
                    json=payload,
                ) as r:
                    if r.status_code != 200:
                        err_body = (await r.aread()).decode("utf-8", errors="ignore")
                        raise self._normalize_http_error(self.name, r.status_code, err_body)
                    async for line in r.aiter_lines():
                        if not line.startswith("data: "):
                            continue
                        chunk = line[6:].strip()
                        if chunk == "[DONE]":
                            break
                        try:
                            delta = json.loads(chunk)["choices"][0]["delta"].get("content", "")
                            if delta:
                                yield delta
                        except Exception:
                            continue
        except LLMProviderError:
            raise
        except (httpx.TimeoutException, httpx.TransportError) as e:
            raise LLMProviderError(self.name, f"Stream interrupted: {e}", 503, retryable=True)

    async def list_models(self) -> List[str]:
        async with httpx.AsyncClient(timeout=10.0) as client:
            r = await client.get(f"{self.base_url}/models", headers=self._headers())
        if r.status_code != 200:
            raise self._normalize_http_error(self.name, r.status_code, r.text)
        return [m["id"] for m in r.json().get("data", []) if "id" in m]


class GroqProvider(OpenAICompatibleProvider):
    """Groq Cloud OpenAI-compatible provider."""

    def __init__(self):
        super().__init__(
            name="groq",
            base_url="https://api.groq.com/openai/v1",
            api_key_getter=lambda: settings.GROQ_API_KEY,
            default_model_getter=lambda: settings.MODEL,
        )


class LLMProviderManager:
    """Centralized provider registry. Never silently switches providers."""

    def __init__(self):
        self._providers: Dict[str, LLMProvider] = {
            "groq": GroqProvider(),
        }
        self._active_provider = "groq"

    def register(self, provider: LLMProvider) -> None:
        self._providers[provider.name] = provider

    def get(self, name: Optional[str] = None) -> LLMProvider:
        target = name or self._active_provider
        if target not in self._providers:
            raise LLMProviderError(target, f"Provider '{target}' is not registered.", 400)
        return self._providers[target]

    async def check_model_available(self, model: Optional[str] = None, provider_name: Optional[str] = None) -> bool:
        provider = self.get(provider_name)
        target = model or settings.MODEL
        models = await provider.list_models()
        return target in models


llm_manager = LLMProviderManager()
