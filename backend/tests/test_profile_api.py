"""Profil API'si, gerçek veritabanında (RLS dahil) uçtan uca.

TEST_DATABASE_URL yoksa atlanır. Kimlik doğrulama burada sahte doğrulayıcıyla geçilir
(gerçeği test_auth.py'de); veritabanı tarafı ise gerçek: user_transaction + RLS.
"""

from __future__ import annotations

import uuid

import psycopg
import pytest
from helpers import DSN, api_client, auth, needs_db, new_user

pytestmark = needs_db


@pytest.fixture
def client():
    with api_client() as c:
        yield c


def contact_of(r) -> dict | None:
    c = r.json()["contact"]
    return None if c is None else {k: v for k, v in c.items() if v is not None}


def test_requires_login(client) -> None:
    assert client.get("/profile").status_code == 401


def test_profile_created_by_trigger_and_updatable(client) -> None:
    a = new_user()
    r = client.get("/profile", headers=auth(a))
    assert r.status_code == 200 and r.json()["full_name"] is None and r.json()["contact"] is None

    r = client.patch(
        "/profile",
        headers=auth(a),
        json={"full_name": "Ada", "target_roles": ["Backend"], "remote_preference": "remote"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["full_name"] == "Ada" and body["target_roles"] == ["Backend"]
    assert body["remote_preference"] == "remote"


@pytest.mark.parametrize(
    "payload",
    [{"user_id": str(uuid.uuid4())}, {"wrapped_dek": "x"}, {"remote_preference": "mars"}],
    ids=["user_id-yazilamaz", "sifreli-alan-yazilamaz", "gecersiz-enum"],
)
def test_profile_rejects_unknown_or_bad_fields(client, payload) -> None:
    assert client.patch("/profile", headers=auth(new_user()), json=payload).status_code == 422


def test_contact_is_encrypted_at_rest(client) -> None:
    a = new_user()
    contact = {"email": "ada@ornek.com", "phone": "+90 555 000 00 00"}
    assert client.put("/profile/contact", headers=auth(a), json=contact).status_code == 204
    assert contact_of(client.get("/profile", headers=auth(a))) == contact

    with psycopg.connect(DSN) as conn:
        raw = conn.execute(
            "select contact_ciphertext, wrapped_dek from public.profiles where user_id = %s", (a,)
        ).fetchone()
    assert raw[0] and raw[1] and b"ornek" not in bytes(raw[0])

    # İkinci yazım aynı veri anahtarını kullanır, okuma hâlâ çalışır.
    client.put("/profile/contact", headers=auth(a), json={"city": "İzmir"})
    assert contact_of(client.get("/profile", headers=auth(a))) == {"city": "İzmir"}

    assert client.delete("/profile/contact", headers=auth(a)).status_code == 204
    assert client.get("/profile", headers=auth(a)).json()["contact"] is None


def test_items_crud_and_isolation(client) -> None:
    a, b = new_user(), new_user()
    r = client.post(
        "/profile/items",
        headers=auth(a),
        json={
            "kind": "experience",
            "data": {"company": "Acme"},
            "text_tr": "Backend geliştirici",
            "skills": ["Python"],
            "start_date": "2022-01-01",
        },
    )
    assert r.status_code == 201
    item = r.json()

    assert [i["id"] for i in client.get("/profile/items", headers=auth(a)).json()] == [item["id"]]
    # B, A'nın öğesini göremez, değiştiremez, silemez
    assert client.get("/profile/items", headers=auth(b)).json() == []
    url = f"/profile/items/{item['id']}"
    assert client.patch(url, headers=auth(b), json={"text_tr": "hack"}).status_code == 404
    assert client.delete(url, headers=auth(b)).status_code == 404

    r = client.patch(url, headers=auth(a), json={"end_date": "2021-01-01"})
    assert r.status_code == 422  # bitiş başlangıçtan önce (veritabanı kısıtı)
    r = client.patch(url, headers=auth(a), json={"end_date": "2024-06-01"})
    assert r.status_code == 200 and r.json()["end_date"] == "2024-06-01"

    assert client.delete(url, headers=auth(a)).status_code == 204
    assert client.get("/profile/items", headers=auth(a)).json() == []


def test_item_validation(client) -> None:
    a = new_user()
    bad = [
        {"kind": "hobi"},
        {"kind": "skill", "user_id": str(uuid.uuid4())},
        {"kind": "skill", "start_date": "2024-01-01", "end_date": "2023-01-01"},
    ]
    for payload in bad:
        assert client.post("/profile/items", headers=auth(a), json=payload).status_code == 422


def test_writes_are_audited(client) -> None:
    a = new_user()
    client.patch("/profile", headers=auth(a), json={"full_name": "Ada"})
    client.put("/profile/contact", headers=auth(a), json={"email": "a@b.c"})
    with psycopg.connect(DSN) as conn:
        actions = [
            r[0]
            for r in conn.execute(
                "select action from public.audit_log where user_id = %s order by id", (a,)
            )
        ]
    assert actions == ["profile.update", "profile.contact.update"]
