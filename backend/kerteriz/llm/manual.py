"""ManualProvider: istemi kullanıcıya verir, kullanıcı istediği sohbet arayüzüne yapıştırır,
cevabı uygulamaya geri yapıştırır. Hiçbir dış servise istek atmaz, anahtar gerektirmez."""

from __future__ import annotations

from kerteriz.llm.base import AwaitingUser, LLMProvider


class ManualProvider(LLMProvider):
    name = "manual"

    async def run(self, task: str, variables: dict[str, str]) -> AwaitingUser:
        return AwaitingUser(prompt=self.build_prompt(task, variables))
