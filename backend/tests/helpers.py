"""Veritabanlı API testleri için ortak yardımcılar. TEST_DATABASE_URL yoksa testler atlanır."""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from contextlib import contextmanager

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg_pool import AsyncConnectionPool

from kerteriz.auth import AuthError, get_verifier
from kerteriz.deps import get_pool
from kerteriz.main import app

DSN = os.environ.get("TEST_DATABASE_URL")
needs_db = pytest.mark.skipif(not DSN, reason="TEST_DATABASE_URL yok")


class FakeVerifier:
    """Jeton = kullanıcı UUID'si. Gerçek doğrulama test_auth.py'de test edilir."""

    def verify(self, token: str) -> dict:
        try:
            return {"sub": str(uuid.UUID(token)), "role": "authenticated"}
        except ValueError as exc:
            raise AuthError("geçersiz") from exc


def new_user() -> str:
    uid = str(uuid.uuid4())
    with psycopg.connect(DSN, autocommit=True) as conn:
        conn.execute("insert into auth.users (id, email) values (%s, %s)", (uid, f"{uid}@test"))
    return uid


def auth(uid: str) -> dict:
    return {"Authorization": f"Bearer {uid}"}


@contextmanager
def api_client(overrides: dict | None = None) -> Iterator[TestClient]:
    holder: dict[str, AsyncConnectionPool] = {}

    async def test_pool() -> AsyncConnectionPool:
        if "p" not in holder:  # TestClient'ın kendi olay döngüsünde açılır
            holder["p"] = AsyncConnectionPool(
                DSN, kwargs={"prepare_threshold": None}, min_size=1, max_size=2, open=False
            )
            await holder["p"].open(wait=True)
        return holder["p"]

    app.dependency_overrides.update(
        {get_verifier: FakeVerifier, get_pool: test_pool, **(overrides or {})}
    )
    try:
        with TestClient(app) as c:
            yield c
            if "p" in holder:
                c.portal.call(holder["p"].close)
    finally:
        app.dependency_overrides.clear()
