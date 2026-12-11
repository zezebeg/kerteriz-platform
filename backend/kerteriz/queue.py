"""İş kuyruğu (Procrastinate).

İşçi `DATABASE_URL_WORKER` ile bağlanır. Bu adres session modunda (port 5432) olmalıdır:
Procrastinate LISTEN/NOTIFY ve oturum düzeyi kilitler kullanır; Supabase'in transaction
havuzu (port 6543) bunları desteklemez.

Şema kurulumu (proje başına bir kez):
    procrastinate --app=kerteriz.queue.app schema --apply
İşçiyi çalıştırma:
    procrastinate --app=kerteriz.queue.app worker
"""

from __future__ import annotations

from urllib.parse import urlsplit

from procrastinate import App, PsycopgConnector

TRANSACTION_POOLER_PORT = 6543


def check_session_mode(dsn: str) -> str:
    """Transaction havuzu adresini erken reddeder: kilitlenen işçi yerine net hata."""
    if urlsplit(dsn).port == TRANSACTION_POOLER_PORT:
        raise ValueError(
            "İş kuyruğu transaction havuzuyla (6543) çalışmaz; "
            "DATABASE_URL_WORKER için session modunu (5432) kullan."
        )
    return dsn


def make_connector(dsn: str) -> PsycopgConnector:
    return PsycopgConnector(conninfo=check_session_mode(dsn))


def _worker_dsn() -> str:
    from kerteriz.config import get_worker_settings

    return get_worker_settings().database_url_worker.get_secret_value()


# Bağlantı ancak app.open_async() / işçi başlarken açılır; içe aktarmak bağlanmaz.
app = App(connector=make_connector(_worker_dsn()))


@app.task(name="kerteriz.ping", queue="health")
def ping(value: str) -> str:
    """Bağlantı testi için en küçük görev; yalnızca değeri geri döndürür."""
    return value
