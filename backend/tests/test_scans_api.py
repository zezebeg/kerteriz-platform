"""Kaynak ayarları ve tarama: sahte kaynak API'leri + gerçek veritabanı."""

from __future__ import annotations

import httpx
import psycopg
import pytest
from helpers import DSN, api_client, auth, needs_db, new_user
from test_sources import handler

from kerteriz.scans import (
    get_careerjet_key,
    get_careerjet_referer,
    get_http_client,
    get_jooble_key,
)
from kerteriz.sources import SCAN_SOURCES

pytestmark = needs_db


async def fake_http():
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        yield c


@pytest.fixture
def client():
    with api_client(
        {
            get_http_client: fake_http,
            get_jooble_key: lambda: "test-key",
            get_careerjet_key: lambda: None,
            get_careerjet_referer: lambda: None,
        }
    ) as c:
        yield c


def _user(client, roles=("Backend Developer",), exclude_senior=False) -> str:
    uid = new_user()
    body = {"target_roles": list(roles), "hard_constraints": {"exclude_senior": exclude_senior}}
    r = client.patch("/profile", headers=auth(uid), json=body)
    assert r.status_code == 200, r.text
    return uid


def _enable(client, uid, source, **config):
    r = client.put(
        f"/sources/{source}", headers=auth(uid), json={"enabled": True, "config": config}
    )
    assert r.status_code == 200, r.text
    return r.json()


def test_sources_listed_and_saved(client) -> None:
    uid = _user(client)
    r = client.get("/sources", headers=auth(uid))
    assert r.status_code == 200, r.text
    assert [s["id"] for s in r.json()] == list(SCAN_SOURCES)
    kinds = {s["id"]: s["kind"] for s in r.json()}
    assert kinds["smartrecruiters"] == "ats" and kinds["remotive"] == "feed"
    careerjet = next(s for s in r.json() if s["id"] == "careerjet")
    assert not careerjet["available"] and "CAREERJET_API_KEY" in careerjet["unavailable_reason"]
    assert all(not s["enabled"] for s in r.json())
    saved = _enable(client, uid, "greenhouse", company_slugs=["Acme", "acme"])
    assert saved["enabled"] and saved["config"]["company_slugs"] == ["acme"]
    bad = {"enabled": True, "config": {"company_slugs": ["../x"]}}
    assert client.put("/sources/lever", headers=auth(uid), json=bad).status_code == 422
    assert client.put("/sources/manual", headers=auth(uid), json=bad).status_code in (404, 422)
    # Başka kullanıcının ayarı görünmez
    other = _user(client)
    assert not any(s["enabled"] for s in client.get("/sources", headers=auth(other)).json())


def test_scan_needs_enabled_source(client) -> None:
    uid = _user(client)
    assert client.post("/scans", headers=auth(uid)).status_code == 422


def test_scan_creates_jobs_and_dedupes(client) -> None:
    uid = _user(client)
    _enable(client, uid, "greenhouse", company_slugs=["acme", "yok"])
    _enable(client, uid, "lever", company_slugs=["acme"])
    _enable(client, uid, "jooble", location="Istanbul")

    r = client.post("/scans", headers=auth(uid))
    assert r.status_code == 201, r.text
    runs = {run["source_id"]: run for run in r.json()["runs"]}
    assert runs["greenhouse"]["cards_collected"] == 1  # "Office Manager" elendi
    assert "yok: bulunamadı" in runs["greenhouse"]["error"]
    assert runs["greenhouse"]["status"] == "completed"
    assert runs["lever"]["new_jobs"] == 1 and runs["jooble"]["new_jobs"] == 1
    assert r.json()["new_jobs"] == 3
    assert runs["greenhouse"]["queries"] == ["Backend Developer"]

    jobs = client.get("/jobs", headers=auth(uid)).json()["items"]
    assert len(jobs) == 3
    gh = next(j for j in jobs if j["sources"] == ["greenhouse"])
    assert gh["title"] == "Senior Backend Engineer" and gh["company"] == "Acme"
    assert gh["remote_type"] == "remote" and gh["parsed_at"] is None
    detail = client.get(f"/jobs/{gh['id']}", headers=auth(uid)).json()
    assert detail["urls"] == ["https://boards.greenhouse.io/acme/jobs/101"]
    assert detail["raw_text"].startswith("Python & PostgreSQL")

    # İkinci tarama: aynı ilanlar yeniden eklenmez
    again = client.post("/scans", headers=auth(uid)).json()
    assert again["new_jobs"] == 0
    assert len(client.get("/jobs", headers=auth(uid)).json()["items"]) == 3
    assert len(client.get("/scans", headers=auth(uid)).json()) == 6

    # Taranan ilan puanlanabilir (metni var)
    t = client.post("/jobs/score", headers=auth(uid), json={"job_ids": [gh["id"]]})
    assert t.status_code == 201, t.text

    # Başka kullanıcı ne ilanları ne taramaları görür; kendi taraması kendi kaydını oluşturur
    other = _user(client)
    assert client.get("/jobs", headers=auth(other)).json()["items"] == []
    assert client.get("/scans", headers=auth(other)).json() == []
    _enable(client, other, "greenhouse", company_slugs=["acme"])
    assert client.post("/scans", headers=auth(other)).json()["new_jobs"] == 1


def test_same_job_from_two_sources_is_merged(client) -> None:
    uid = _user(client, roles=())
    _enable(client, uid, "greenhouse", company_slugs=["acme"])
    first = client.post("/scans", headers=auth(uid)).json()
    assert first["new_jobs"] == 2  # sorgu yok: şirketin tüm ilanları

    # Aynı ilan elle de eklenmiş gibi farklı bir kaynaktan görülsün
    with psycopg.connect(DSN) as conn:
        job_id = conn.execute(
            "select id from public.jobs where user_id = %s and title = %s",
            (uid, "Senior Backend Engineer"),
        ).fetchone()[0]
        n = conn.execute(
            "select count(*) from public.job_sightings "
            "where job_id = %s and scan_run_id is not null",
            (job_id,),
        ).fetchone()[0]
    assert n == 1

    from kerteriz.scans import ingest
    from kerteriz.sources import JobCard

    card = JobCard(
        source_id="lever",
        external_id="acme:other-id",
        url="https://jobs.lever.co/acme/other-id",
        title="Senior Backend Engineer",
        company="acme",
        location="Remote - EMEA",
    )

    async def run():
        async with await psycopg.AsyncConnection.connect(DSN) as conn:
            cur = await conn.execute("select id from public.scan_runs where user_id = %s", (uid,))
            run_id = (await cur.fetchone())[0]
            return await ingest(conn, uid, run_id, [card])

    assert client.portal.call(run) == 0
    jobs = client.get("/jobs", headers=auth(uid)).json()["items"]
    merged = next(j for j in jobs if j["id"] == str(job_id))
    assert sorted(merged["sources"]) == ["greenhouse", "lever"]
    assert len(jobs) == 2


def test_senior_titles_skipped_by_default(client) -> None:
    uid = new_user()
    client.patch("/profile", headers=auth(uid), json={"target_roles": ["Backend Developer"]})
    _enable(client, uid, "greenhouse", company_slugs=["acme"])
    _enable(client, uid, "lever", company_slugs=["acme"])
    runs = {r["source_id"]: r for r in client.post("/scans", headers=auth(uid)).json()["runs"]}
    # Greenhouse'taki tek uygun ilan "Senior Backend Engineer": ayar varsayılan açık, alınmaz
    assert runs["greenhouse"]["skipped_senior"] == 1 and runs["greenhouse"]["new_jobs"] == 0
    assert runs["lever"]["new_jobs"] == 1
    titles = [j["title"] for j in client.get("/jobs", headers=auth(uid)).json()["items"]]
    assert titles == ["Backend Developer"]


def test_remotive_min_interval(client) -> None:
    uid = _user(client)
    _enable(client, uid, "remotive")
    first = client.post("/scans", headers=auth(uid)).json()["runs"]
    assert first[0]["source_id"] == "remotive" and first[0]["status"] == "completed"
    again = client.post("/scans", headers=auth(uid)).json()["runs"][0]
    assert again["cards_collected"] == 0 and "6 saatte bir" in again["error"]
