"""LLM client abstractions for Gemini, OpenAI-compatible APIs, and offline dry-run."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Protocol


class LLMClient(Protocol):
    """Protocol for LLM text generation backends."""

    model: str

    def generate(self, system_prompt: str, user_prompt: str) -> str:
        """Generate documentation text from system and user prompts."""
        ...


class GeminiClient:
    """Google Gemini client using google-genai SDK with zero-dependency REST fallback."""

    REST_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/interactions"

    def __init__(
        self,
        model: str = "gemini-4-hydrogen",
        api_key: str | None = None,
        max_output_tokens: int = 8192,
        timeout_seconds: int = 120,
    ) -> None:
        resolved_key = (
            api_key
            or os.environ.get("GEMINI_API_KEY")
            or os.environ.get("GOOGLE_API_KEY")
        )
        if not resolved_key:
            raise RuntimeError(
                "Missing Gemini API key. Set GEMINI_API_KEY or pass --api-key."
            )

        self.model = model
        self.api_key = resolved_key
        self.max_output_tokens = max_output_tokens
        self.timeout_seconds = timeout_seconds

        try:
            from google import genai  # type: ignore

            self._client = genai.Client(api_key=resolved_key)
        except ImportError:
            self._client = None

    def generate(self, system_prompt: str, user_prompt: str) -> str:
        if self._client is not None:
            interaction = self._client.interactions.create(
                model=self.model,
                system_instruction=system_prompt,
                input=user_prompt,
                generation_config={"max_output_tokens": self.max_output_tokens},
            )
            return (interaction.output_text or "").strip()
        return self._generate_rest(system_prompt, user_prompt)

    def _generate_rest(self, system_prompt: str, user_prompt: str) -> str:
        payload = {
            "model": self.model,
            "system_instruction": system_prompt,
            "input": user_prompt,
            "generation_config": {"max_output_tokens": self.max_output_tokens},
        }
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            self.REST_ENDPOINT,
            data=data,
            headers={
                "Content-Type": "application/json",
                "x-goog-api-key": self.api_key,
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_seconds) as resp:
                body = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"Gemini API HTTP error {exc.code}: {detail}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"Failed to reach Gemini API: {exc.reason}") from exc

        if isinstance(body.get("output_text"), str):
            return body["output_text"].strip()

        # Extract text from outputs/steps if output_text is absent in raw REST response
        texts: list[str] = []
        for item in body.get("outputs") or body.get("steps") or []:
            if isinstance(item, dict):
                if isinstance(item.get("text"), str):
                    texts.append(item["text"])
                for part in item.get("content") or item.get("parts") or []:
                    if isinstance(part, dict) and isinstance(part.get("text"), str):
                        texts.append(part["text"])
        return "\n".join(texts).strip()


class OpenAICompatClient:
    """Zero-dependency client for OpenAI-compatible or local Ollama HTTP endpoints."""

    def __init__(
        self,
        model: str = "gpt-4o-mini",
        base_url: str | None = None,
        api_key: str | None = None,
        max_output_tokens: int = 4096,
        timeout_seconds: int = 120,
    ) -> None:
        self.model = model
        self.base_url = (
            base_url
            or os.environ.get("OPENAI_BASE_URL")
            or "https://api.openai.com/v1"
        ).rstrip("/")
        self.api_key = api_key or os.environ.get("OPENAI_API_KEY") or "ollama"
        self.max_output_tokens = max_output_tokens
        self.timeout_seconds = timeout_seconds

    def generate(self, system_prompt: str, user_prompt: str) -> str:
        url = f"{self.base_url}/chat/completions"
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "max_tokens": self.max_output_tokens,
        }
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=data,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_seconds) as resp:
                body = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"LLM HTTP error {exc.code}: {detail}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"Failed to reach LLM endpoint {url}: {exc.reason}") from exc

        choices = body.get("choices") or []
        if not choices:
            raise RuntimeError(f"Unexpected LLM response format: {body}")
        return (choices[0].get("message", {}).get("content") or "").strip()


class DryRunClient:
    """Offline structural client for testing and previewing without an API key."""

    def __init__(self, model: str = "dry-run") -> None:
        self.model = model

    def generate(self, system_prompt: str, user_prompt: str) -> str:
        first_line = next(
            (line.strip("# ").strip() for line in user_prompt.splitlines() if line.strip()),
            "Documentation Section",
        )
        return (
            f"# {first_line}\n\n"
            "> **[Dry-Run Mode]** Generated without calling an external LLM. "
            "Configure `GEMINI_API_KEY` (or `--provider openai-compat`) for full AI-written prose.\n\n"
            "## Context Summary\n\n"
            f"- Prompt size: {len(user_prompt):,} characters\n"
            f"- System role: {system_prompt.splitlines()[0]}\n"
        )


def create_llm_client(
    provider: str = "gemini",
    model: str | None = None,
    api_key: str | None = None,
    base_url: str | None = None,
) -> LLMClient:
    """Factory function to instantiate the requested LLM backend."""
    normalized = provider.lower().strip()
    if normalized == "gemini":
        return GeminiClient(
            model=model or os.environ.get("DOCGEN_MODEL", "gemini-4-hydrogen"),
            api_key=api_key,
        )
    if normalized in ("openai-compat", "openai", "ollama"):
        return OpenAICompatClient(
            model=model or os.environ.get("DOCGEN_MODEL", "gpt-4o-mini"),
            base_url=base_url,
            api_key=api_key,
        )
    if normalized == "dry-run":
        return DryRunClient(model=model or "dry-run")
    raise ValueError(f"Unsupported LLM provider: {provider}")
