from __future__ import annotations

from kerteriz.config import LLMProviderName
from kerteriz.llm.base import LLMProvider
from kerteriz.llm.manual import ManualProvider


def get_provider(name: LLMProviderName | str) -> LLMProvider:
    """Seçim `LLM_PROVIDER` ortam değişkeninden gelir; görev kodu hangisi olduğunu bilmez."""
    name = LLMProviderName(name)
    if name is LLMProviderName.manual:
        return ManualProvider()
    # BridgeProvider (Claude Code dosya köprüsü) ve LiteLLMProvider (ücretli API) ileride.
    raise NotImplementedError(f"'{name.value}' sağlayıcısı henüz yok; LLM_PROVIDER=manual kullan")
