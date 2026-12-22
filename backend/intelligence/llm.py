"""Provider-independent LLM abstraction supporting Gemini (default) and Ollama."""

from __future__ import annotations

import json
import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Iterator

import httpx

from backend.config import JarvisConfig
from backend.core.exceptions import ConfigurationError, NetworkError
from backend.core.logging_config import redact_secrets

logger = logging.getLogger("jarvis.intelligence.llm")


@dataclass(frozen=True)
class LLMMessage:
    """Single message passed to an LLM provider."""

    role: str  # "user" | "assistant" | "system"
    content: str


@dataclass(frozen=True)
class LLMResponse:
    """Normalized LLM generation response."""

    text: str
    provider: str
    model: str
    success: bool = True
    error: str | None = None


@dataclass(frozen=True)
class ProviderStatus:
    """Connection/health status for an LLM provider."""

    provider: str
    model: str
    available: bool
    message: str


class BaseLLMProvider(ABC):
    """Abstract interface implemented by every AI backend."""

    name: str
    model: str

    @abstractmethod
    def generate_response(
        self,
        messages: list[LLMMessage],
        *,
        system_prompt: str | None = None,
        temperature: float = 0.6,
        max_tokens: int = 512,
    ) -> LLMResponse:
        """Generate a complete response for ``messages``."""

    def stream_response(
        self,
        messages: list[LLMMessage],
        *,
        system_prompt: str | None = None,
        temperature: float = 0.6,
        max_tokens: int = 512,
    ) -> Iterator[str]:
        """Yield text chunks. Providers without streaming fall back to a single chunk."""
        result = self.generate_response(
            messages,
            system_prompt=system_prompt,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        if not result.success:
            raise NetworkError(result.error or "LLM generation failed.")
        yield result.text

    @abstractmethod
    def check_connection(self) -> ProviderStatus:
        """Validate configuration and reachability without exposing credentials."""

    def get_model_info(self) -> dict[str, str]:
        return {"provider": self.name, "model": self.model}


class GeminiProvider(BaseLLMProvider):
    """Google Gemini REST API provider (API key transmitted via HTTP header, never URL)."""

    name = "gemini"
    _BASE_URL = "https://generativelanguage.googleapis.com/v1beta"

    def __init__(
        self,
        *,
        api_key: str | None,
        model: str = "gemini-3.5-flash-lite",
        timeout: float = 30.0,
        client: httpx.Client | None = None,
    ) -> None:
        self._api_key = (api_key or "").strip() or None
        self.model = model.strip() or "gemini-3.5-flash-lite"
        self._timeout = timeout
        self._client = client

    def _get_client(self) -> tuple[httpx.Client, bool]:
        if self._client is not None:
            return self._client, False
        return httpx.Client(timeout=self._timeout), True

    def _headers(self) -> dict[str, str]:
        if not self._api_key:
            raise ConfigurationError(
                "GEMINI_API_KEY is not configured. Add it to your .env file to enable Gemini AI responses."
            )
        return {
            "Content-Type": "application/json",
            "x-goog-api-key": self._api_key,
        }

    def _build_payload(
        self,
        messages: list[LLMMessage],
        *,
        system_prompt: str | None,
        temperature: float,
        max_tokens: int,
    ) -> dict[str, object]:
        contents: list[dict[str, object]] = []
        for msg in messages:
            if msg.role == "system":
                continue
            gemini_role = "model" if msg.role == "assistant" else "user"
            contents.append({"role": gemini_role, "parts": [{"text": msg.content}]})

        payload: dict[str, object] = {
            "contents": contents,
            "generationConfig": {
                "temperature": temperature,
                "maxOutputTokens": max_tokens,
            },
        }
        if system_prompt:
            payload["system_instruction"] = {"parts": [{"text": system_prompt}]}
        return payload

    @staticmethod
    def _extract_error_message(response: httpx.Response) -> str:
        try:
            body = response.json()
            msg = (body.get("error") or {}).get("message")
            if msg:
                return redact_secrets(str(msg).strip())
        except Exception:
            pass
        return f"HTTP {response.status_code}"

    @staticmethod
    def _extract_text(data: dict[str, object]) -> str:
        candidates = data.get("candidates")
        if not isinstance(candidates, list) or not candidates:
            return ""
        first = candidates[0]
        if not isinstance(first, dict):
            return ""
        content = first.get("content")
        if not isinstance(content, dict):
            return ""
        parts = content.get("parts")
        if not isinstance(parts, list):
            return ""
        return "".join(str(p.get("text", "")) for p in parts if isinstance(p, dict))

    def generate_response(
        self,
        messages: list[LLMMessage],
        *,
        system_prompt: str | None = None,
        temperature: float = 0.6,
        max_tokens: int = 512,
    ) -> LLMResponse:
        if not self._api_key:
            return LLMResponse(
                text="",
                provider=self.name,
                model=self.model,
                success=False,
                error="GEMINI_API_KEY is missing. Set it in .env or switch JARVIS_LLM_PROVIDER to 'ollama'.",
            )

        url = f"{self._BASE_URL}/models/{self.model}:generateContent"
        payload = self._build_payload(
            messages,
            system_prompt=system_prompt,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        client, owns_client = self._get_client()
        try:
            response = client.post(url, headers=self._headers(), json=payload)
            if response.status_code >= 400:
                detail = self._extract_error_message(response)
                logger.error("Gemini API returned HTTP %d: %s", response.status_code, detail)
                return LLMResponse(
                    text="",
                    provider=self.name,
                    model=self.model,
                    success=False,
                    error=f"Gemini API error ({response.status_code}): {detail}",
                )
            text = self._extract_text(response.json()).strip()
            if not text:
                return LLMResponse(
                    text="",
                    provider=self.name,
                    model=self.model,
                    success=False,
                    error="Gemini returned an empty response.",
                )
            return LLMResponse(text=text, provider=self.name, model=self.model, success=True)
        except httpx.TimeoutException:
            logger.error("Gemini API request timed out.")
            return LLMResponse(
                text="",
                provider=self.name,
                model=self.model,
                success=False,
                error="Gemini API request timed out. Please try again.",
            )
        except httpx.HTTPError as exc:
            logger.error("Gemini HTTP error: %s", type(exc).__name__)
            return LLMResponse(
                text="",
                provider=self.name,
                model=self.model,
                success=False,
                error="Unable to reach the Gemini API. Please check your internet connection.",
            )
        finally:
            if owns_client:
                client.close()

    def stream_response(
        self,
        messages: list[LLMMessage],
        *,
        system_prompt: str | None = None,
        temperature: float = 0.6,
        max_tokens: int = 512,
    ) -> Iterator[str]:
        if not self._api_key:
            raise ConfigurationError(
                "GEMINI_API_KEY is missing. Set it in .env or switch JARVIS_LLM_PROVIDER to 'ollama'."
            )

        url = f"{self._BASE_URL}/models/{self.model}:streamGenerateContent?alt=sse"
        payload = self._build_payload(
            messages,
            system_prompt=system_prompt,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        client, owns_client = self._get_client()
        try:
            with client.stream("POST", url, headers=self._headers(), json=payload) as response:
                if response.status_code >= 400:
                    response.read()
                    detail = self._extract_error_message(response)
                    raise NetworkError(f"Gemini streaming error (HTTP {response.status_code}): {detail}")
                for line in response.iter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    raw = line[len("data:"):].strip()
                    if not raw or raw == "[DONE]":
                        continue
                    try:
                        chunk_data = json.loads(raw)
                    except json.JSONDecodeError:
                        continue
                    text = self._extract_text(chunk_data)
                    if text:
                        yield text
        except httpx.HTTPError as exc:
            raise NetworkError(f"Gemini streaming network error: {type(exc).__name__}", cause=exc) from exc
        finally:
            if owns_client:
                client.close()

    def check_connection(self) -> ProviderStatus:
        if not self._api_key:
            return ProviderStatus(
                provider=self.name,
                model=self.model,
                available=False,
                message="GEMINI_API_KEY is not set in .env.",
            )
        url = f"{self._BASE_URL}/models/{self.model}"
        client, owns_client = self._get_client()
        try:
            response = client.get(url, headers=self._headers())
            if response.status_code == 200:
                return ProviderStatus(
                    provider=self.name,
                    model=self.model,
                    available=True,
                    message=f"Gemini model '{self.model}' reachable.",
                )
            return ProviderStatus(
                provider=self.name,
                model=self.model,
                available=False,
                message=f"Gemini returned HTTP {response.status_code}.",
            )
        except httpx.HTTPError:
            return ProviderStatus(
                provider=self.name,
                model=self.model,
                available=False,
                message="Unable to reach Gemini API.",
            )
        finally:
            if owns_client:
                client.close()


class OllamaProvider(BaseLLMProvider):
    """Optional local LLM provider backed by Ollama."""

    name = "ollama"

    def __init__(
        self,
        *,
        base_url: str = "http://localhost:11434",
        model: str = "llama3.2",
        timeout: float = 60.0,
        client: httpx.Client | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self.model = model.strip() or "llama3.2"
        self._timeout = timeout
        self._client = client

    def _get_client(self) -> tuple[httpx.Client, bool]:
        if self._client is not None:
            return self._client, False
        return httpx.Client(timeout=self._timeout), True

    def _build_messages(
        self,
        messages: list[LLMMessage],
        system_prompt: str | None,
    ) -> list[dict[str, str]]:
        formatted: list[dict[str, str]] = []
        if system_prompt:
            formatted.append({"role": "system", "content": system_prompt})
        for msg in messages:
            formatted.append({"role": msg.role, "content": msg.content})
        return formatted

    def generate_response(
        self,
        messages: list[LLMMessage],
        *,
        system_prompt: str | None = None,
        temperature: float = 0.6,
        max_tokens: int = 512,
    ) -> LLMResponse:
        url = f"{self._base_url}/api/chat"
        payload = {
            "model": self.model,
            "messages": self._build_messages(messages, system_prompt),
            "stream": False,
            "options": {"temperature": temperature, "num_predict": max_tokens},
        }
        client, owns_client = self._get_client()
        try:
            response = client.post(url, json=payload)
            if response.status_code >= 400:
                return LLMResponse(
                    text="",
                    provider=self.name,
                    model=self.model,
                    success=False,
                    error=f"Ollama returned HTTP {response.status_code}. Ensure model '{self.model}' is pulled.",
                )
            data = response.json()
            text = str((data.get("message") or {}).get("content", "")).strip()
            if not text:
                return LLMResponse(
                    text="",
                    provider=self.name,
                    model=self.model,
                    success=False,
                    error="Ollama returned an empty response.",
                )
            return LLMResponse(text=text, provider=self.name, model=self.model, success=True)
        except httpx.HTTPError:
            return LLMResponse(
                text="",
                provider=self.name,
                model=self.model,
                success=False,
                error=f"Unable to reach Ollama at {self._base_url}. Ensure Ollama is running.",
            )
        finally:
            if owns_client:
                client.close()

    def stream_response(
        self,
        messages: list[LLMMessage],
        *,
        system_prompt: str | None = None,
        temperature: float = 0.6,
        max_tokens: int = 512,
    ) -> Iterator[str]:
        url = f"{self._base_url}/api/chat"
        payload = {
            "model": self.model,
            "messages": self._build_messages(messages, system_prompt),
            "stream": True,
            "options": {"temperature": temperature, "num_predict": max_tokens},
        }
        client, owns_client = self._get_client()
        try:
            with client.stream("POST", url, json=payload) as response:
                if response.status_code >= 400:
                    raise NetworkError(f"Ollama streaming error (HTTP {response.status_code}).")
                for line in response.iter_lines():
                    if not line:
                        continue
                    try:
                        chunk = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    content = (chunk.get("message") or {}).get("content")
                    if content:
                        yield str(content)
        except httpx.HTTPError as exc:
            raise NetworkError(
                f"Unable to reach Ollama at {self._base_url}.",
                cause=exc,
            ) from exc
        finally:
            if owns_client:
                client.close()

    def check_connection(self) -> ProviderStatus:
        url = f"{self._base_url}/api/tags"
        client, owns_client = self._get_client()
        try:
            response = client.get(url)
            if response.status_code == 200:
                models = [str(m.get("name", "")) for m in response.json().get("models", [])]
                if any(self.model in m for m in models):
                    return ProviderStatus(
                        provider=self.name,
                        model=self.model,
                        available=True,
                        message=f"Ollama running with model '{self.model}'.",
                    )
                return ProviderStatus(
                    provider=self.name,
                    model=self.model,
                    available=False,
                    message=f"Ollama is running, but model '{self.model}' is not pulled.",
                )
            return ProviderStatus(
                provider=self.name,
                model=self.model,
                available=False,
                message=f"Ollama returned HTTP {response.status_code}.",
            )
        except httpx.HTTPError:
            return ProviderStatus(
                provider=self.name,
                model=self.model,
                available=False,
                message=f"Ollama is not reachable at {self._base_url}.",
            )
        finally:
            if owns_client:
                client.close()


class DisabledLLMProvider(BaseLLMProvider):
    """Explicit no-op provider when LLM responses are disabled."""

    name = "none"
    model = "none"

    def generate_response(
        self,
        messages: list[LLMMessage],
        *,
        system_prompt: str | None = None,
        temperature: float = 0.6,
        max_tokens: int = 512,
    ) -> LLMResponse:
        return LLMResponse(
            text="",
            provider=self.name,
            model=self.model,
            success=False,
            error="AI provider is disabled (JARVIS_LLM_PROVIDER=none). Only deterministic commands are active.",
        )

    def check_connection(self) -> ProviderStatus:
        return ProviderStatus(
            provider=self.name,
            model=self.model,
            available=False,
            message="LLM provider is disabled in configuration.",
        )


def create_llm_provider(config: JarvisConfig, *, provider_override: str | None = None) -> BaseLLMProvider:
    """Create the configured LLM provider."""
    provider_name = (provider_override or config.llm_provider or "gemini").strip().lower()
    if provider_name == "gemini":
        return GeminiProvider(api_key=config.gemini_api_key, model=config.gemini_model)
    if provider_name == "ollama":
        return OllamaProvider(base_url=config.ollama_base_url, model=config.ollama_model)
    return DisabledLLMProvider()
