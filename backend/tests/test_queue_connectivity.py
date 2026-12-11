"""İş kuyruğu bağlantı testi.

İşçinin veritabanına session modunda bağlanıp Procrastinate'i çalıştırabildiğini doğrular:
  1. LISTEN/NOTIFY gidip geliyor (transaction havuzunda gelmez).
  2. Procrastinate şeması kurulu.
  3. Bir iş kuyruğa konuyor ve işçi tarafından çalıştırılıp "succeeded" oluyor.

QUEUE_TEST_DATABASE_URL tanımlı değilse gerçek bağlantı testleri atlanır. Supabase için
değer genellikle DATABASE_URL_WORKER ile aynıdır (session pooler, port 5432). Önce şema:
    procrastinate --app=kerteriz.queue.app schema --apply
"""

from __future__ import annotations

import asyncio
import os
import sys
import uuid

import psycopg
import pytest

from kerteriz.queue import app, check_session_mode, make_connector

DSN = os.environ.get("QUEUE_TEST_DATABASE_URL")
needs_db = pytest.mark.skipif(not DSN, reason="QUEUE_TEST_DATABASE_URL yok")


def run(coro):
    # Windows'un varsayılan döngüsü (Proactor) psycopg'nin async modunu desteklemez.
    if sys.platform == "win32":
        return asyncio.run(coro, loop_factory=asyncio.SelectorEventLoop)
    return asyncio.run(coro)


def test_transaction_pooler_port_rejected() -> None:
    with pytest.raises(ValueError, match="5432"):
        check_session_mode("postgresql://u:p@aws-0-eu-central-1.pooler.supabase.com:6543/postgres")
    dsn = "postgresql://u:p@aws-0-eu-central-1.pooler.supabase.com:5432/postgres"
    assert check_session_mode(dsn) == dsn


@needs_db
def test_listen_notify_round_trip() -> None:
    channel = f"kerteriz_test_{uuid.uuid4().hex[:8]}"
    payload = uuid.uuid4().hex

    async def go() -> list[str]:
        listener = await psycopg.AsyncConnection.connect(DSN, autocommit=True)
        sender = await psycopg.AsyncConnection.connect(DSN, autocommit=True)
        try:
            await listener.execute(f"listen {channel}")
            await sender.execute("select pg_notify(%s, %s)", (channel, payload))
            return [n.payload async for n in listener.notifies(timeout=10, stop_after=1)]
        finally:
            await listener.close()
            await sender.close()

    assert run(go()) == [payload], "NOTIFY ulaşmadı: adres transaction havuzu (6543) olabilir"


@needs_db
def test_procrastinate_schema_installed() -> None:
    async def go() -> object:
        async with await psycopg.AsyncConnection.connect(DSN) as conn:
            cur = await conn.execute("select to_regclass('procrastinate_jobs')")
            return (await cur.fetchone())[0]

    assert run(go()) is not None, (
        "Procrastinate şeması yok. Kur: procrastinate --app=kerteriz.queue.app schema --apply"
    )


@needs_db
def test_job_is_deferred_and_executed() -> None:
    marker = f"ping-{uuid.uuid4().hex}"

    async def go() -> str:
        # replace_connector: görevler bu modüldeki `app`'e kayıtlı; yalnızca bağlantıyı değiştir.
        with app.replace_connector(make_connector(DSN)):
            async with app.open_async():
                job_id = await app.configure_task("kerteriz.ping").defer_async(value=marker)
                # wait=False: kuyruk boşalınca işçi durur; listen_notify=True gerçek yolu dener.
                await asyncio.wait_for(
                    app.run_worker_async(
                        queues=["health"],
                        wait=False,
                        listen_notify=True,
                        install_signal_handlers=False,
                    ),
                    timeout=30,
                )
                rows = await app.connector.execute_query_all_async(
                    "select status::text as status from procrastinate_jobs where id = %(id)s",
                    id=job_id,
                )
                return rows[0]["status"]

    assert run(go()) == "succeeded"
