"""Paylaşılan FastAPI bağımlılıkları: bağlantı havuzu ve kullanıcı işlemi.

Kullanıcı verisine dokunan her uç nokta `UserDB` alır. Bu bağlantı zaten
`user_transaction()` içindedir (rol = authenticated, talepler = doğrulanmış JWT), yani RLS
uygulanır. Uç nokta başarıyla dönerse işlem commit edilir, hata olursa geri alınır.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Annotated

import psycopg
from fastapi import Depends
from psycopg_pool import AsyncConnectionPool

from kerteriz.auth import CurrentUser
from kerteriz.config import get_api_settings
from kerteriz.crypto import EnvelopeCipher, get_cipher
from kerteriz.db import user_transaction

_pool: AsyncConnectionPool | None = None
_pool_lock = asyncio.Lock()


async def get_pool() -> AsyncConnectionPool:
    """Havuz ilk istekte açılır; böylece uygulama veritabanı olmadan da başlar (/health)."""
    global _pool
    if _pool is None:
        async with _pool_lock:
            if _pool is None:
                pool = AsyncConnectionPool(
                    get_api_settings().database_url_api.get_secret_value(),
                    # Transaction havuzu (6543) sunucu tarafı hazırlanmış ifadeleri desteklemez.
                    kwargs={"prepare_threshold": None},
                    min_size=1,
                    max_size=5,
                    open=False,
                )
                await pool.open(wait=True, timeout=10)
                _pool = pool
    return _pool


async def close_pool() -> None:
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None


async def user_db(
    user: CurrentUser, pool: Annotated[AsyncConnectionPool, Depends(get_pool)]
) -> AsyncIterator[psycopg.AsyncConnection]:
    async with pool.connection() as conn, user_transaction(conn, user) as c:
        yield c


UserDB = Annotated[psycopg.AsyncConnection, Depends(user_db)]
Cipher = Annotated[EnvelopeCipher, Depends(get_cipher)]
