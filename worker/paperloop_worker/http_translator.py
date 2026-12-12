"""OpenAI-compatible chat translator for paper-bilingual-tex prose dumps.

This is a deliberately narrow translation backend, not an agent: one request per
section dump, one Chinese line per prose run, no tools and no autonomous actions.
The endpoint and key come from environment variables so no credential is stored
in the repository.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

from .codex_translator import build_prompt, parse_translation, TranslationError


class OpenAIChatTranslator:
    def __init__(self, *, base_url: str, model: str, api_key: str | None = None,
                 timeout_seconds: int = 120, temperature: float = 0.0):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.timeout_seconds = timeout_seconds
        self.temperature = temperature

    @classmethod
    def from_env(cls) -> "OpenAIChatTranslator":
        base = os.environ.get("PAPERLOOP_TRANSLATOR_URL")
        model = os.environ.get("PAPERLOOP_TRANSLATOR_MODEL")
        key = os.environ.get("PAPERLOOP_TRANSLATOR_KEY")
        if not base or not model:
            raise TranslationError("ENV_DEPENDENCY_MISSING",
                                   "set PAPERLOOP_TRANSLATOR_URL and PAPERLOOP_TRANSLATOR_MODEL")
        return cls(base_url=base, model=model, api_key=key)

    def __call__(self, dump_text: str, relative: str) -> list[str]:
        expected = dump_text.count("### [")
        if expected == 0:
            return []
        prompt = build_prompt(dump_text, expected)
        payload = {
            "model": self.model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": self.temperature,
        }
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json",
                     **({"Authorization": f"Bearer {self.api_key}"} if self.api_key else {})},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                body = json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, ValueError) as exc:
            raise TranslationError("TRANSLATION_FAILED", f"translator request failed: {exc}") from exc
        choices = body.get("choices") if isinstance(body, dict) else None
        if not isinstance(choices, list) or not choices:
            raise TranslationError("TRANSLATION_FAILED", "translator returned no choices")
        message = choices[0].get("message", {}) if isinstance(choices[0], dict) else {}
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, str):
            raise TranslationError("TRANSLATION_FAILED", "translator returned no message content")
        return parse_translation(content, expected)
