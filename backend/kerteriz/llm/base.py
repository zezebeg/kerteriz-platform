"""`LLMProvider` arayüzü.

Görev kodu yalnızca bu arayüzü bilir:
    outcome = await provider.run(task, variables)
    if isinstance(outcome, AwaitingUser):   # manuel mod: istemi kullanıcıya göster
        ...  # llm_tasks.status = 'awaiting_response', prompt = outcome.prompt
    else:                                    # Completed: çıktı şemaya göre doğrulanmış
        ...
Kullanıcı (ya da köprü) cevabı getirdiğinde:
    output = provider.accept_response(task, raw_text)   # şemaya uymazsa LLMOutputError
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

from kerteriz.llm.contracts import render_prompt, validate_output


@dataclass(frozen=True)
class AwaitingUser:
    """İstem hazır; cevap dışarıdan (kullanıcı yapıştırması / köprü) gelecek."""

    prompt: str


@dataclass(frozen=True)
class Completed:
    output: dict[str, Any]
    raw: str
    model_version: str | None = None


LLMOutcome = AwaitingUser | Completed


class LLMProvider(ABC):
    name: str  # llm_provider enum değeri: manual | bridge | api

    def build_prompt(self, task: str, variables: dict[str, str]) -> str:
        return render_prompt(task, variables)

    @abstractmethod
    async def run(self, task: str, variables: dict[str, str]) -> LLMOutcome: ...

    def accept_response(self, task: str, raw: str) -> dict[str, Any]:
        """Dışarıdan gelen ham cevabı doğrular. Bütün sağlayıcılar için aynı kural."""
        return validate_output(task, raw)
