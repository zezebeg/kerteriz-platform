"""Yapılandırma.

API ve arka plan işçisi için AYRI ayar sınıfları vardır. `service_role` anahtarı yalnızca
WorkerSettings'te tanımlıdır; ApiSettings'te bu alan hiç yoktur. Böylece API kodunun bu
anahtara erişmesi yapısal olarak engellenir.
"""

from __future__ import annotations

import base64
import binascii
from enum import StrEnum
from functools import lru_cache

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class LLMProviderName(StrEnum):
    manual = "manual"
    bridge = "bridge"
    api = "api"


class _Common(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    environment: str = "local"
    supabase_url: str
    supabase_anon_key: SecretStr
    embedding_model: str = "intfloat/multilingual-e5-small"
    llm_provider: LLMProviderName = LLMProviderName.manual
    # Envelope encryption ana anahtarı (base64, 32 bayt). İletişim bilgileri ve CV dosyaları için.
    kerteriz_master_key: SecretStr

    @field_validator("kerteriz_master_key")
    @classmethod
    def _master_key_is_32_bytes(cls, v: SecretStr) -> SecretStr:
        # Hatalı anahtarla başlayıp veriyi sonradan açılamaz şekilde şifrelemek yerine hemen dur.
        try:
            raw = base64.b64decode(v.get_secret_value(), validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError("KERTERIZ_MASTER_KEY geçerli base64 değil") from exc
        if len(raw) != 32:
            raise ValueError(f"KERTERIZ_MASTER_KEY 32 bayt olmalı, {len(raw)} bayt")
        return v


class ApiSettings(_Common):
    database_url_api: SecretStr
    cors_origins: list[str] = ["http://localhost:5173"]
    # Ücretli API sağlayıcısı ileride; manuel modda boş kalır.
    kerteriz_llm_api_key: SecretStr | None = None
    # Jooble ilan arama API'si (ücretsiz anahtar). Yoksa Jooble kaynağı kapalı görünür.
    jooble_api_key: SecretStr | None = None
    # Careerjet yayıncı API anahtarı (ücretsiz). Yoksa Careerjet kaynağı kapalı görünür.
    careerjet_api_key: SecretStr | None = None
    # Careerjet yayıncı kaydındaki web sitesi; API her istekte bunu Referer olarak ister.
    careerjet_referer: str | None = None

    @field_validator("cors_origins")
    @classmethod
    def _no_wildcard(cls, v: list[str]) -> list[str]:
        if "*" in v:
            raise ValueError("CORS için '*' kullanılamaz; kökenleri tek tek yaz.")
        return v


class WorkerSettings(_Common):
    database_url_worker: SecretStr
    supabase_service_role_key: SecretStr


@lru_cache
def get_api_settings() -> ApiSettings:
    return ApiSettings()  # type: ignore[call-arg]


@lru_cache
def get_worker_settings() -> WorkerSettings:
    return WorkerSettings()  # type: ignore[call-arg]
