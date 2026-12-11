"""İlan ekleme → parse_job görevi → cevap → ilan alanları, gerçek veritabanında."""

from __future__ import annotations

import json

import psycopg
import pytest
from helpers import DSN, api_client, auth, needs_db, new_user

from kerteriz.jobs import structured_fingerprint, text_fingerprint

pytestmark = needs_db

JOB_TEXT = (
    "Acme A.Ş. İzmir ofisi için Backend Geliştirici arıyor. Aranan nitelikler: Python, "
    "PostgreSQL, en az 3 yıl deneyim. Tercihen Kubernetes. Başvuru: ik@acme.example"
)


def parse_output(ref: str = "J1", **over) -> str:
    item = {
        "job_ref": ref,
        "title": "Backend Geliştirici",
        "company": "Acme A.Ş.",
        "location": "İzmir",
        "remote_type": "hybrid",
        "seniority": "mid",
        "required_skills": ["Python", "PostgreSQL"],
        "preferred_skills": ["Kubernetes"],
        "min_experience_years": 3,
        "language": "tr",
        "apply_email": "ik@acme.example",
        **over,
    }
    return json.dumps({"task": "parse_job", "items": [item]}, ensure_ascii=False)


@pytest.fixture
def client():
    with api_client() as c:
        yield c


def _add(client, uid, text=JOB_TEXT, url="https://acme.example/ilan/42"):
    return client.post("/jobs", headers=auth(uid), json={"text": text, "url": url})


def test_add_job_creates_task_and_sighting(client) -> None:
    a = new_user()
    r = _add(client, a)
    assert r.status_code == 201, r.text
    job, task = r.json()["job"], r.json()["llm_task"]
    assert job["title"] is None and job["parsed_at"] is None
    assert job["urls"] == ["https://acme.example/ilan/42"]
    assert task["task"] == "parse_job" and '<ilan ref="J1">' in task["prompt"]
    with psycopg.connect(DSN) as conn:
        job_ids = conn.execute(
            "select job_ids from public.llm_tasks where id = %s", (task["id"],)
        ).fetchone()[0]
    assert [str(j) for j in job_ids] == [job["id"]]


def test_parse_response_fills_job_fields(client) -> None:
    a = new_user()
    created = _add(client, a).json()
    r = client.post(
        f"/llm-tasks/{created['llm_task']['id']}/response",
        headers=auth(a),
        json={"raw": parse_output()},
    )
    assert r.status_code == 200, r.text
    job = client.get(f"/jobs/{created['job']['id']}", headers=auth(a)).json()
    assert job["title"] == "Backend Geliştirici" and job["remote_type"] == "hybrid"
    assert job["required_skills"] == ["Python", "PostgreSQL"]
    assert float(job["min_experience_years"]) == 3 and job["parsed_at"]

    with psycopg.connect(DSN) as conn:
        fp = conn.execute(
            "select fingerprint from public.jobs where id = %s", (created["job"]["id"],)
        ).fetchone()[0]
    assert fp == structured_fingerprint("Acme A.Ş.", "Backend Geliştirici", "İzmir")


def test_wrong_job_ref_rejected_and_nothing_written(client) -> None:
    a = new_user()
    created = _add(client, a).json()
    url = f"/llm-tasks/{created['llm_task']['id']}/response"
    r = client.post(url, headers=auth(a), json={"raw": parse_output(ref="J2")})
    assert r.status_code == 422 and "referans" in r.json()["problems"][0]
    assert client.get(f"/jobs/{created['job']['id']}", headers=auth(a)).json()["title"] is None
    # Doğru cevapla tekrar denenebilir
    assert client.post(url, headers=auth(a), json={"raw": parse_output()}).status_code == 200


def test_same_text_is_duplicate(client) -> None:
    a = new_user()
    first = _add(client, a).json()["job"]["id"]
    r = _add(client, a, text="  " + JOB_TEXT.replace(" ", "   ") + "  ", url=None)
    assert r.status_code == 409 and r.json()["detail"]["job_id"] == first
    # Başka kullanıcı aynı ilanı kendi listesine ekleyebilir
    assert _add(client, new_user()).status_code == 201


def test_structured_duplicate_keeps_both_without_error(client) -> None:
    a = new_user()
    t1 = _add(client, a).json()["llm_task"]["id"]
    t2 = _add(client, a, text=JOB_TEXT + " Farklı yazılmış ikinci kopya.", url=None).json()
    for tid in (t1, t2["llm_task"]["id"]):
        r = client.post(f"/llm-tasks/{tid}/response", headers=auth(a), json={"raw": parse_output()})
        assert r.status_code == 200
    with psycopg.connect(DSN) as conn:
        fp2 = conn.execute(
            "select fingerprint from public.jobs where id = %s", (t2["job"]["id"],)
        ).fetchone()[0]
    assert fp2.startswith("text:")  # çakışınca metin parmak izi kalır


def test_list_get_delete_and_isolation(client) -> None:
    a, b = new_user(), new_user()
    job_id = _add(client, a).json()["job"]["id"]
    assert [j["id"] for j in client.get("/jobs", headers=auth(a)).json()["items"]] == [job_id]
    assert client.get("/jobs", headers=auth(b)).json() == {"items": [], "total": 0}
    assert client.get(f"/jobs/{job_id}", headers=auth(b)).status_code == 404
    assert client.delete(f"/jobs/{job_id}", headers=auth(b)).status_code == 404
    assert client.delete(f"/jobs/{job_id}", headers=auth(a)).status_code == 204
    assert client.get(f"/jobs/{job_id}", headers=auth(a)).status_code == 404


@pytest.mark.parametrize(
    "payload",
    [
        {"text": "kısa"},
        {"text": JOB_TEXT, "url": "javascript:alert(1)"},
        {"text": JOB_TEXT, "url": "file:///etc/passwd"},
        {"text": JOB_TEXT, "user_id": "x"},
    ],
    ids=["kisa-metin", "js-url", "file-url", "fazla-alan"],
)
def test_bad_input_rejected(client, payload) -> None:
    assert client.post("/jobs", headers=auth(new_user()), json=payload).status_code == 422


def test_fingerprints() -> None:
    assert text_fingerprint("Merhaba  Dünya!") == text_fingerprint("merhaba dünya")
    assert structured_fingerprint(None, "x", None) == ""
    assert structured_fingerprint("ACME", "Dev", None) == structured_fingerprint("acme", "dev", "")


def test_list_pagination_filters_and_bulk_delete(client) -> None:
    a, b = new_user(), new_user()
    titles = ["SOC Analyst", "Senior SOC Analyst", "Sr. Network Engineer", "IT Destek Uzmanı"]
    with psycopg.connect(DSN) as conn:
        ids = [
            str(
                conn.execute(
                    "insert into public.jobs (user_id, fingerprint, title, raw_text) "
                    "values (%s, %s, %s, 'metin') returning id",
                    (a, f"t:{i}", t),
                ).fetchone()[0]
            )
            for i, t in enumerate(titles)
        ]
        conn.execute(
            "insert into public.job_sightings (user_id, job_id, source_id) "
            "values (%s, %s, 'greenhouse')",
            (a, ids[0]),
        )
    h = auth(a)
    page1 = client.get("/jobs", headers=h, params={"limit": 3}).json()
    page2 = client.get("/jobs", headers=h, params={"limit": 3, "offset": 3}).json()
    assert page1["total"] == page2["total"] == 4
    assert len(page1["items"]) == 3 and len(page2["items"]) == 1
    assert {j["id"] for j in page1["items"] + page2["items"]} == set(ids)

    junior = client.get("/jobs", headers=h, params={"hide_senior": True}).json()
    assert sorted(j["title"] for j in junior["items"]) == ["IT Destek Uzmanı", "SOC Analyst"]
    assert junior["total"] == 2
    gh = client.get("/jobs", headers=h, params={"source": "greenhouse"}).json()
    assert [j["id"] for j in gh["items"]] == [ids[0]] and gh["items"][0]["sources"] == [
        "greenhouse"
    ]

    # Toplu silme: başkasının ilanına dokunamaz
    r = client.post("/jobs/delete", headers=auth(b), json={"job_ids": ids})
    assert r.status_code == 200 and r.json() == {"deleted": 0}
    r = client.post("/jobs/delete", headers=h, json={"job_ids": ids[1:3]})
    assert r.json() == {"deleted": 2}
    assert client.get("/jobs", headers=h).json()["total"] == 2
