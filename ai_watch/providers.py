"""LLM プロバイダの共通インターフェース (Claude / Gemini / Mock)。"""

from __future__ import annotations

import os
from abc import ABC, abstractmethod
from typing import Callable


class Provider(ABC):
    """system プロンプトと user プロンプトを受け取り、テキストを返す。"""

    name: str = "provider"

    @abstractmethod
    def generate(self, system: str, prompt: str, *, json_mode: bool = False) -> str: ...


class ClaudeProvider(Provider):
    name = "claude"

    def __init__(self, model: str | None = None, api_key: str | None = None, max_tokens: int = 4096):
        import anthropic  # 遅延 import

        self.model = model or os.getenv("CLAUDE_MODEL", "claude-sonnet-5-5")
        self.max_tokens = max_tokens
        self.client = anthropic.Anthropic(api_key=api_key or os.getenv("ANTHROPIC_API_KEY"))

    def generate(self, system: str, prompt: str, *, json_mode: bool = False) -> str:
        if json_mode:
            system += "\n\n出力は JSON オブジェクトのみ。前後に説明文やコードフェンスを付けないこと。"
        resp = self.client.messages.create(
            model=self.model,
            max_tokens=self.max_tokens,
            system=system,
            messages=[{"role": "user", "content": prompt}],
        )
        return "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")


class GeminiProvider(Provider):
    name = "gemini"

    def __init__(self, model: str | None = None, api_key: str | None = None):
        from google import genai  # 遅延 import (pip install google-genai)

        self.model = model or os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
        self._types = genai.types
        self.client = genai.Client(api_key=api_key or os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY"))

    def generate(self, system: str, prompt: str, *, json_mode: bool = False) -> str:
        config = self._types.GenerateContentConfig(
            system_instruction=system,
            response_mime_type="application/json" if json_mode else "text/plain",
        )
        resp = self.client.models.generate_content(model=self.model, contents=prompt, config=config)
        return resp.text or ""


class MockProvider(Provider):
    """API キー無しで動作確認するためのダミー。responder(system, prompt) -> str"""

    def __init__(self, name: str, responder: Callable[[str, str], str]):
        self.name = name
        self.responder = responder
        self.calls: list[tuple[str, str]] = []

    def generate(self, system: str, prompt: str, *, json_mode: bool = False) -> str:
        self.calls.append((system, prompt))
        return self.responder(system, prompt)


def build_provider(kind: str) -> Provider:
    kind = kind.lower()
    if kind == "claude":
        return ClaudeProvider()
    if kind == "gemini":
        return GeminiProvider()
    raise ValueError(f"unknown provider: {kind} (claude / gemini)")
