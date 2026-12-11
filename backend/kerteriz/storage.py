"""Supabase Storage: şifreli CV dosyaları (`cv-files` özel bucket'ı, klasör = user_id).

İstek kullanıcının kendi jetonuyla atılır; service_role kullanılmaz. Storage'ın
RLS politikası kullanıcıyı yalnızca kendi klasörüne yazdırır. Dosyaya yalnızca şifreli
blob (`nonce || ciphertext`) gider.
"""

from __future__ import annotations

from typing import Protocol

import httpx

from kerteriz.config import get_api_settings

BUCKET = "cv-files"


class StorageError(Exception):
    pass


class CVStorage(Protocol):
    async def put(self, user_token: str, path: str, blob: bytes) -> None: ...


class SupabaseStorage:
    def __init__(self, supabase_url: str, anon_key: str) -> None:
        self._base = f"{supabase_url.rstrip('/')}/storage/v1/object/{BUCKET}"
        self._anon_key = anon_key

    async def put(self, user_token: str, path: str, blob: bytes) -> None:
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.post(
                f"{self._base}/{path}",
                content=blob,
                headers={
                    "Authorization": f"Bearer {user_token}",
                    "apikey": self._anon_key,
                    "Content-Type": "application/octet-stream",
                    "x-upsert": "false",
                },
            )
        if r.status_code >= 300:
            # Gövde günlüğe yazılmaz: hata mesajı kullanıcı verisi içerebilir.
            raise StorageError(f"Storage yüklemesi başarısız: HTTP {r.status_code}")


def get_storage() -> CVStorage:
    s = get_api_settings()
    return SupabaseStorage(s.supabase_url, s.supabase_anon_key.get_secret_value())
