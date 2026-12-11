"""Uyum skoru: score_match görevi → match_scores → karar, gerçek veritabanında."""

from __future__ import annotations

import json
from uuid import uuid4

import psycopg
import pytest
from helpers import DSN, api_client, auth, needs_db, new_user

from kerteriz.scoring import decide_verdict

JOB = (
    "Acme A.Ş. İzmir için Backend Geliştirici arıyor. Zorunlu: Python, PostgreSQL. "
    "Tercihen Kubernetes. En az 3 yıl deneyim."
)


def score_output(refs, scores=None, blockers=()) -> str:
    s = scores or {
        "required_skills": 40,
        "role": 20,
        "seniority": 15,
        "preferred_skills": 5,
        "location": 10,
        "language": 5,
    }
    items = [
        {
            "job_ref": r,
            "scores": s,
            "matched_skills": ["Python"],
            "missing_skills": ["Kubernetes"],
            "blockers": list(blockers),
            "reasoning": "Rol ve beceriler uyumlu.",
        }
        for r in refs
    ]
    return json.dumps({"task": "score_match", "items": items}, ensure_ascii=False)


@pytest.fixture
def client():
    with api_client() as c:
        yield c


def _setup_user(client, with_profile=True, n_jobs=1):
    uid = new_user()
    if with_profile:
        client.patch(
            "/profile",
            headers=auth(uid),
            json={"full_name": "Ada Gizli", "target_roles": ["Backend"]},
        )
        client.put("/profile/contact", headers=auth(uid), json={"email": "gizli@ornek.com"})
        client.post(
            "/profile/items",
            headers=auth(uid),
            json={
                "kind": "experience",
                "data": {"title": "Geliştirici", "company": "Beta"},
                "skills": ["Python"],
                "start_date": "2021-01-01",
            },
        )
    jobs = [
        client.post("/jobs", headers=auth(uid), json={"text": f"{JOB} Kopya {i}."}).json()["job"][
            "id"
        ]
        for i in range(n_jobs)
    ]
    return uid, jobs


@needs_db
def test_score_flow_and_verdict(client) -> None:
    uid, (j1, j2) = _setup_user(client, n_jobs=2)
    r = client.post("/jobs/score", headers=auth(uid), json={"job_ids": [j1, j2]})
    assert r.status_code == 201, r.text
    task = r.json()
    prompt = task["prompt"]
    assert '<ilan ref="J1">' in prompt and '<ilan ref="J2">' in prompt
    assert "Backend" in prompt and "Geliştirici @ Beta" in prompt
    # Kişisel veri isteme girmez
    assert "Ada Gizli" not in prompt and "gizli@ornek.com" not in prompt

    r = client.post(
        f"/llm-tasks/{task['id']}/response",
        headers=auth(uid),
        json={"raw": score_output(["J1", "J2"])},
    )
    assert r.status_code == 200, r.text
    s = client.get(f"/jobs/{j1}/score", headers=auth(uid)).json()
    assert s["total_score"] == 95 and s["verdict"] == "recommend"
    assert s["scores"]["role"] == 20 and s["missing_skills"] == ["Kubernetes"]

    listed = {j["id"]: j for j in client.get("/jobs", headers=auth(uid)).json()["items"]}
    assert listed[j2]["total_score"] == 95 and listed[j2]["verdict"] == "recommend"

    with psycopg.connect(DSN) as conn:
        task_ids = conn.execute(
            "select distinct llm_task_id from public.match_scores where user_id = %s", (uid,)
        ).fetchall()
    assert [str(t[0]) for t in task_ids] == [task["id"]]


@needs_db
def test_blocker_caps_verdict_and_rescore_keeps_history(client) -> None:
    uid, (j1,) = _setup_user(client)
    for blockers in ((), ("AB çalışma izni şart",)):
        t = client.post("/jobs/score", headers=auth(uid), json={"job_ids": [j1]}).json()
        r = client.post(
            f"/llm-tasks/{t['id']}/response",
            headers=auth(uid),
            json={"raw": score_output(["J1"], blockers=blockers)},
        )
        assert r.status_code == 200
    s = client.get(f"/jobs/{j1}/score", headers=auth(uid)).json()
    assert s["verdict"] == "review" and s["blockers"] == ["AB çalışma izni şart"]
    with psycopg.connect(DSN) as conn:
        n = conn.execute("select count(*) from public.match_scores where job_id = %s", (j1,))
        assert n.fetchone()[0] == 2


@needs_db
def test_wrong_refs_rejected(client) -> None:
    uid, (j1,) = _setup_user(client)
    t = client.post("/jobs/score", headers=auth(uid), json={"job_ids": [j1]}).json()
    r = client.post(
        f"/llm-tasks/{t['id']}/response",
        headers=auth(uid),
        json={"raw": score_output(["J1", "J2"])},
    )
    assert r.status_code == 422
    assert client.get(f"/jobs/{j1}/score", headers=auth(uid)).status_code == 404


@needs_db
def test_out_of_range_score_rejected_by_schema(client) -> None:
    uid, (j1,) = _setup_user(client)
    t = client.post("/jobs/score", headers=auth(uid), json={"job_ids": [j1]}).json()
    bad = score_output(
        ["J1"],
        scores={
            "required_skills": 99,
            "role": 20,
            "seniority": 15,
            "preferred_skills": 5,
            "location": 10,
            "language": 5,
        },
    )
    r = client.post(f"/llm-tasks/{t['id']}/response", headers=auth(uid), json={"raw": bad})
    assert r.status_code == 422


@needs_db
def test_needs_profile_and_own_jobs(client) -> None:
    uid, (j1,) = _setup_user(client, with_profile=False)
    assert client.post("/jobs/score", headers=auth(uid), json={"job_ids": [j1]}).status_code == 422
    other, _ = _setup_user(client, n_jobs=0)
    # Başkasının ilanı RLS yüzünden görünmez
    r = client.post("/jobs/score", headers=auth(other), json={"job_ids": [j1]})
    assert r.status_code == 404
    too_many = {"job_ids": [str(uuid4()) for _ in range(51)]}
    assert client.post("/jobs/score", headers=auth(uid), json=too_many).status_code == 422


@pytest.mark.parametrize(
    ("total", "blockers", "expected"),
    [
        (70, [], "recommend"),
        (69, [], "review"),
        (50, [], "review"),
        (49, [], "skip"),
        (95, ["vize yok"], "review"),
        (30, ["vize yok"], "skip"),
    ],
)
def test_decide_verdict(total, blockers, expected) -> None:
    assert decide_verdict(total, blockers, 70, 50) == expected


@needs_db
def test_score_task_linked_to_job(client) -> None:
    """İlan sayfası açık puanlama görevini bulabilsin diye görev ilana bağlanır."""
    uid, job_ids = _setup_user(client)
    task = client.post("/jobs/score", headers=auth(uid), json={"job_ids": job_ids}).json()
    query = {"job_id": job_ids[0], "status": "awaiting_response"}
    listed = client.get("/llm-tasks", headers=auth(uid), params=query).json()
    assert task["id"] in [t["id"] for t in listed]


def _respond(client, uid, task_id, raw):
    return client.post(f"/llm-tasks/{task_id}/response", headers=auth(uid), json={"raw": raw})


def _scored(client, uid, job_id) -> bool:
    return client.get(f"/jobs/{job_id}/score", headers=auth(uid)).status_code == 200


@needs_db
def test_fifty_jobs_in_one_task(client) -> None:
    uid, jobs = _setup_user(client, n_jobs=50)
    t = client.post("/jobs/score", headers=auth(uid), json={"job_ids": jobs}).json()
    assert t["progress"] == {"done": 0, "total": 50}
    # İlan metinleri kısaltılmadan, hepsi tek istemde
    assert t["prompt"].count("<ilan ref=") == 50 and f"{JOB} Kopya 49." in t["prompt"]
    r = _respond(client, uid, t["id"], score_output([f"J{i}" for i in range(1, 51)]))
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "completed" and r.json()["progress"]["done"] == 50


@needs_db
def test_truncated_response_saves_complete_items_and_asks_rest(client) -> None:
    uid, (j1, j2, j3) = _setup_user(client, n_jobs=3)
    t = client.post("/jobs/score", headers=auth(uid), json={"job_ids": [j1, j2, j3]}).json()
    full = score_output(["J1", "J2", "J3"])
    cut = full[: full.index('"job_ref": "J3"') + 40]  # J3 yarıda kesik
    r = _respond(client, uid, t["id"], "```json\n" + cut)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "awaiting_response"
    assert body["progress"] == {"done": 2, "total": 3}
    assert 'ref="J3"' in body["prompt"] and 'ref="J1"' not in body["prompt"]
    assert body["error"]  # kesik kısım kullanıcıya bildirilir
    assert _scored(client, uid, j1) and _scored(client, uid, j2) and not _scored(client, uid, j3)

    # Eski (J1) tekrar gelirse yok sayılır; J3 ile görev tamamlanır
    r = _respond(client, uid, t["id"], score_output(["J1", "J3"]))
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "completed"
    assert r.json()["progress"] == {"done": 3, "total": 3}
    assert len(r.json()["output"]["items"]) == 3 and _scored(client, uid, j3)
    # Başka kullanıcı görevi göremez
    other, _ = _setup_user(client, n_jobs=0)
    assert client.get(f"/llm-tasks/{t['id']}", headers=auth(other)).status_code == 404


@needs_db
def test_bad_item_does_not_block_others(client) -> None:
    uid, (j1, j2) = _setup_user(client, n_jobs=2)
    t = client.post("/jobs/score", headers=auth(uid), json={"job_ids": [j1, j2]}).json()
    data = json.loads(score_output(["J1", "J2"]))
    data["items"][1]["scores"]["required_skills"] = 99  # şemaya aykırı
    r = _respond(client, uid, t["id"], json.dumps(data))
    assert r.status_code == 200, r.text
    assert r.json()["progress"] == {"done": 1, "total": 2}
    assert _scored(client, uid, j1) and not _scored(client, uid, j2)


@needs_db
def test_nothing_usable_is_rejected(client) -> None:
    uid, (j1,) = _setup_user(client)
    t = client.post("/jobs/score", headers=auth(uid), json={"job_ids": [j1]}).json()
    r = _respond(client, uid, t["id"], '{"task": "score_match", "items": [{"job_ref": "J1", "sc')
    assert r.status_code == 422
    assert client.get(f"/llm-tasks/{t['id']}", headers=auth(uid)).json()["progress"]["done"] == 0
