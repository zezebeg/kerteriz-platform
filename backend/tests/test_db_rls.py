"""user_transaction'ın RLS'i gerçekten uyguladığını gerçek bir veritabanında doğrular.

TEST_DATABASE_URL tanımlı değilse atlanır. Beklenen veritabanı: migration + RLS testleri
uygulanmış (supabase/tests/rls_isolation.test.sql'deki A ve B kullanıcıları ve ilanları var).
"""

import asyncio
import os

import pytest

from kerteriz.db import connect, user_transaction

DSN = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DSN, reason="TEST_DATABASE_URL yok")

USER_A = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
USER_B = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"


async def _count_jobs(claims: dict | None) -> int:
    conn = await connect(DSN)
    try:
        if claims is None:
            cur = await conn.execute("select count(*) from public.jobs")
            return (await cur.fetchone())[0]
        async with user_transaction(conn, claims) as c:
            cur = await c.execute("select count(*) from public.jobs")
            return (await cur.fetchone())[0]
    finally:
        await conn.close()


def test_owner_connection_bypasses_rls_which_is_why_helper_exists() -> None:
    # Sahip bağlantısı iki kullanıcının ilanını da görür: kullanıcı sorgusu ASLA böyle çalışmamalı.
    assert asyncio.run(_count_jobs(None)) >= 2


def test_user_transaction_isolates_users() -> None:
    a = asyncio.run(_count_jobs({"sub": USER_A, "role": "authenticated"}))
    b = asyncio.run(_count_jobs({"sub": USER_B, "role": "authenticated"}))
    assert a == 1 and b == 1


def test_role_is_reset_after_transaction() -> None:
    async def run() -> str:
        conn = await connect(DSN)
        try:
            async with user_transaction(conn, {"sub": USER_A}):
                pass
            cur = await conn.execute("select current_user")
            return (await cur.fetchone())[0]
        finally:
            await conn.close()

    assert asyncio.run(run()) != "authenticated"


def test_missing_or_invalid_sub_rejected() -> None:
    for claims in ({}, {"sub": "admin"}, {"sub": None}):
        with pytest.raises(PermissionError):
            asyncio.run(_count_jobs(claims))
