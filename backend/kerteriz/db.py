"""Veritabanı erişimi — kullanıcı isteklerinde RLS'in GERÇEKTEN uygulanmasını sağlar.

Neden gerekli: Backend Supabase'e doğrudan PostgreSQL bağlantısıyla bağlanır. Migration'ları
`postgres` çalıştırdığı için tabloların sahibi odur ve tablo sahibi RLS'e TABİ DEĞİLDİR.
Kullanıcı sorguları bu bağlantıda olduğu gibi çalıştırılırsa her kullanıcı herkesin verisini görür.

Kural:
  * Kullanıcı isteğindeki her sorgu `user_transaction()` içinde çalışır. Bu fonksiyon işlemin
    başında rolü `authenticated`'a indirir ve doğrulanmış JWT taleplerini ayarlar; Supabase'in
    `auth.uid()` fonksiyonu bunları okur. `SET LOCAL` olduğu için işlem bitince geri döner.
  * Talepler yalnızca imzası doğrulanmış JWT'den gelir; istemcinin gönderdiği kimlik
    asla kullanılmaz.
  * Bu modül dışında kullanıcı verisine sorgu atılmaz.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from uuid import UUID

import psycopg


async def connect(dsn: str) -> psycopg.AsyncConnection:
    # prepare_threshold=None: Supabase'in transaction havuzu (port 6543) sunucu tarafı
    # hazırlanmış ifadeleri desteklemez; kapatmak iki havuz modunda da güvenli çalışır.
    return await psycopg.AsyncConnection.connect(dsn, prepare_threshold=None, autocommit=False)


@asynccontextmanager
async def user_transaction(
    conn: psycopg.AsyncConnection, verified_claims: dict[str, Any]
) -> AsyncIterator[psycopg.AsyncConnection]:
    """Doğrulanmış JWT talepleriyle, `authenticated` rolünde bir işlem açar."""
    sub = verified_claims.get("sub")
    try:
        UUID(str(sub))
    except (TypeError, ValueError) as exc:
        raise PermissionError("Geçerli bir kullanıcı kimliği (sub) yok") from exc

    async with conn.transaction():
        await conn.execute("set local role authenticated")
        await conn.execute(
            "select set_config('request.jwt.claims', %s, true)",
            (json.dumps(verified_claims),),
        )
        yield conn
