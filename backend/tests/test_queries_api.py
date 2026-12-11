"""Arama sorguları: ekle/kapat/sil, yapay zekâ önerisi, taramada kullanım (gerçek veritabanı)."""

from __future__ import annotations

import json

import httpx
import pytest
from helpers import api_client, auth, needs_db, new_user
from test_sources import handler

from kerteriz.scans import get_http_client, get_jooble_key

pytestmark = needs_db


async def fake_http():
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        yield c


@pytest.fixture
def client():
    with api_client({get_http_client: fake_http, get_jooble_key: lambda: "test-key"}) as c:
        yield c


def _user(client, roles=("SOC Analyst",)) -> str:
    uid = new_user()
    body = {"target_roles": list(roles), "hard_constraints": {"exclude_senior": False}}
    assert client.patch("/profile", headers=auth(uid), json=body).status_code == 200
    return uid


def test_crud_and_isolation(client) -> None:
    uid, other = _user(client), _user(client)
    h = auth(uid)
    r = client.post(
        "/search-queries", headers=h, json={"query": "  Siber   Güvenlik ", "language": "tr"}
    )
    assert r.status_code == 201, r.text
    q = r.json()
    assert q["query"] == "Siber Güvenlik" and q["enabled"] and not q["generated"]
    dup = {"query": "Siber Güvenlik", "language": "tr"}
    assert client.post("/search-queries", headers=h, json=dup).status_code == 409
    # Aynı metin farklı dilde ayrı kayıt
    assert (
        client.post("/search-queries", headers=h, json={**dup, "language": "en"}).status_code == 201
    )

    off = client.patch(f"/search-queries/{q['id']}", headers=h, json={"enabled": False})
    assert off.status_code == 200 and off.json()["enabled"] is False
    assert len(client.get("/search-queries", headers=h).json()) == 2

    # Başka kullanıcı ne görür ne değiştirir
    assert client.get("/search-queries", headers=auth(other)).json() == []
    assert (
        client.patch(
            f"/search-queries/{q['id']}", headers=auth(other), json={"enabled": True}
        ).status_code
        == 404
    )
    assert client.delete(f"/search-queries/{q['id']}", headers=auth(other)).status_code == 404
    assert client.delete(f"/search-queries/{q['id']}", headers=h).status_code == 204
    assert len(client.get("/search-queries", headers=h).json()) == 1


def test_suggest_adds_generated_queries(client) -> None:
    uid = _user(client)
    h = auth(uid)
    client.post("/search-queries", headers=h, json={"query": "SIEM", "language": "en"})
    task = client.post("/search-queries/suggest", headers=h).json()
    assert task["task"] == "expand_queries" and task["status"] == "awaiting_response"
    assert "SOC Analyst" in task["prompt"]

    output = {
        "task": "expand_queries",
        "queries": [
            {"query": "Güvenlik Operasyon Uzmanı", "language": "tr", "type": "title",
             "rationale": "SOC'un Türkçe karşılığı"},
            {"query": "SIEM", "language": "en", "type": "skill", "rationale": "zaten var"},
            {"query": "Blue Team", "language": "en", "type": "adjacent", "rationale": "komşu"},
        ],
    }  # fmt: skip
    r = client.post(
        f"/llm-tasks/{task['id']}/response",
        headers=h,
        json={"raw": json.dumps(output, ensure_ascii=False)},
    )
    assert r.status_code == 200, r.text
    listed = {q["query"]: q for q in client.get("/search-queries", headers=h).json()}
    assert set(listed) == {"SIEM", "Güvenlik Operasyon Uzmanı", "Blue Team"}
    assert listed["Blue Team"]["generated"] and not listed["SIEM"]["generated"]


def test_suggest_needs_profile(client) -> None:
    uid = new_user()
    assert client.post("/search-queries/suggest", headers=auth(uid)).status_code == 422


def test_scan_uses_enabled_queries(client) -> None:
    # Hedef rol "SOC Analyst" Greenhouse örneğindeki hiçbir unvana uymaz;
    # listedeki açık sorgu "backend" ise "Senior Backend Engineer"ı bulur.
    uid = _user(client)
    h = auth(uid)
    client.put(
        "/sources/greenhouse",
        headers=h,
        json={"enabled": True, "config": {"company_slugs": ["acme"]}},
    )
    q = client.post("/search-queries", headers=h, json={"query": "backend", "language": "en"})
    run = client.post("/scans", headers=h).json()["runs"][0]
    assert run["queries"] == ["backend"] and run["new_jobs"] == 1

    # Sorgu kapatılınca hedef rollere düşer
    client.patch(f"/search-queries/{q.json()['id']}", headers=h, json={"enabled": False})
    run = client.post("/scans", headers=h).json()["runs"][0]
    assert run["queries"] == ["SOC Analyst"] and run["cards_collected"] == 0
