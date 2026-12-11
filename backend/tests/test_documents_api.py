"""Butonla belge üretimi: görev → doğrulama (uydurma referans, dil, alıcı) → generated_documents."""

from __future__ import annotations

import json

import psycopg
import pytest
from helpers import DSN, api_client, auth, needs_db, new_user

pytestmark = needs_db

JOB = (
    "Acme A.Ş. İzmir için Backend Geliştirici arıyor. Zorunlu: Python, PostgreSQL. "
    "Başvurular için: ik@acme.example adresine CV gönderin."
)


@pytest.fixture
def client():
    with api_client() as c:
        yield c


def _setup(client):
    uid = new_user()
    h = auth(uid)
    client.patch(
        "/profile", headers=h, json={"full_name": "Ada Lovelace", "target_roles": ["Backend"]}
    )
    client.put("/profile/contact", headers=h, json={"email": "gizli@ornek.com", "phone": "555"})
    items = [
        client.post("/profile/items", headers=h, json=body).json()["id"]
        for body in (
            {
                "kind": "experience",
                "data": {"title": "Geliştirici", "company": "Beta"},
                "text_tr": "API geliştirdim",
                "skills": ["Python"],
                "start_date": "2021-01-01",
            },
            {"kind": "skill", "data": {"title": "PostgreSQL"}},
        )
    ]
    job_id = client.post("/jobs", headers=h, json={"text": JOB}).json()["job"]["id"]
    return uid, job_id, items


def _request(client, uid, job_id, **body):
    r = client.post(f"/jobs/{job_id}/documents", headers=auth(uid), json=body)
    assert r.status_code == 201, r.text
    return r.json()


def _answer(client, uid, task_id, output):
    return client.post(
        f"/llm-tasks/{task_id}/response",
        headers=auth(uid),
        json={"raw": json.dumps(output, ensure_ascii=False)},
    )


def cv_output(lang="tr", ref="P1"):
    return {
        "task": "generate_cv",
        "language": lang,
        "headline": {"text": "Backend Geliştirici", "sources": [ref]},
        "summary": {"text": "Python ile API geliştiren mühendis.", "sources": ["P1", "P2"]},
        "experience": [
            {
                "item_ref": "P1",
                "title": "Geliştirici",
                "organization": "Beta",
                "start": "2021-01",
                "end": None,
                "bullets": [{"text": "API geliştirdi.", "sources": ["P1"]}],
            }
        ],
        "skills": [{"name": "PostgreSQL", "sources": ["P2"]}],
        "education": [],
        "certifications": [],
        "languages": [],
        "projects": [],
    }


def test_cv_generation_with_source_map(client) -> None:
    uid, job_id, (exp_id, skill_id) = _setup(client)
    task = _request(client, uid, job_id, kind="cv", language="tr")
    assert task["task"] == "generate_cv"
    prompt = task["prompt"]
    assert "P1 [experience] Geliştirici @ Beta" in prompt and "P2 [skill] PostgreSQL" in prompt
    assert "gizli@ornek.com" not in prompt and "555" not in prompt

    assert _answer(client, uid, task["id"], cv_output()).status_code == 200
    docs = client.get(f"/jobs/{job_id}/documents", headers=auth(uid)).json()
    assert len(docs) == 1 and docs[0]["kind"] == "cv"
    smap = docs[0]["source_map"]
    assert smap["summary"] == [exp_id, skill_id]
    assert smap["experience[0].bullets[0]"] == [exp_id] and smap["skills[0]"] == [skill_id]


def test_invented_reference_rejected(client) -> None:
    uid, job_id, _ = _setup(client)
    task = _request(client, uid, job_id, kind="cv", language="tr")
    r = _answer(client, uid, task["id"], cv_output(ref="P9"))
    assert r.status_code == 422 and "P9" in r.json()["problems"][0]
    assert client.get(f"/jobs/{job_id}/documents", headers=auth(uid)).json() == []


def test_wrong_language_rejected(client) -> None:
    uid, job_id, _ = _setup(client)
    task = _request(client, uid, job_id, kind="cv", language="en")
    assert _answer(client, uid, task["id"], cv_output(lang="tr")).status_code == 422


def test_cover_letter(client) -> None:
    uid, job_id, (exp_id, _) = _setup(client)
    task = _request(client, uid, job_id, kind="cover_letter", tone="warm")
    assert "Ada Lovelace" in task["prompt"] and "warm" in task["prompt"]
    out = {
        "task": "generate_cover_letter",
        "language": "tr",
        "body": "Merhaba, " + "x" * 250,
        "sources": ["P1"],
    }
    assert _answer(client, uid, task["id"], out).status_code == 200
    doc = client.get(f"/jobs/{job_id}/documents", headers=auth(uid)).json()[0]
    assert doc["source_map"] == {"body": [exp_id]}


@pytest.mark.parametrize(
    ("recipient", "expected"),
    [("ik@acme.example", 200), (None, 200), ("hr@acme.example", 422)],
    ids=["ilanda-var", "yok", "uydurma"],
)
def test_email_recipient_must_come_from_job(client, recipient, expected) -> None:
    uid, job_id, _ = _setup(client)
    task = _request(client, uid, job_id, kind="email")
    out = {
        "task": "generate_email",
        "language": "tr",
        "subject": "Backend Geliştirici başvurusu",
        "body": "Merhaba, ilanınız için başvuruyorum. " * 3,
        "suggested_recipient": recipient,
    }
    assert _answer(client, uid, task["id"], out).status_code == expected


def test_follow_up_requires_days(client) -> None:
    uid, job_id, _ = _setup(client)
    r = client.post(
        f"/jobs/{job_id}/documents",
        headers=auth(uid),
        json={"kind": "email", "email_context": "follow_up"},
    )
    assert r.status_code == 422
    task = _request(client, uid, job_id, kind="email", email_context="follow_up", days_since=10)
    assert "10 gün" in task["prompt"]


def test_edit_delete_and_isolation(client) -> None:
    uid, job_id, _ = _setup(client)
    task = _request(client, uid, job_id, kind="cv")
    _answer(client, uid, task["id"], cv_output())
    doc_id = client.get(f"/jobs/{job_id}/documents", headers=auth(uid)).json()[0]["id"]

    other = new_user()
    assert client.get(f"/documents/{doc_id}", headers=auth(other)).status_code == 404
    assert (
        client.post(
            f"/jobs/{job_id}/documents", headers=auth(other), json={"kind": "cv"}
        ).status_code
        == 404
    )

    edited = {"headline": "Kıdemli Backend Geliştirici"}
    r = client.patch(f"/documents/{doc_id}", headers=auth(uid), json={"edited_content": edited})
    assert r.status_code == 200 and r.json()["edited_content"] == edited
    assert r.json()["content"]["headline"]["text"] == "Backend Geliştirici"  # orijinal korunur
    assert client.delete(f"/documents/{doc_id}", headers=auth(uid)).status_code == 204
    with psycopg.connect(DSN) as conn:
        actions = [
            r[0]
            for r in conn.execute(
                "select action from public.audit_log "
                "where user_id = %s and action like 'document.%%' order by id",
                (uid,),
            )
        ]
    assert actions == [
        "document.cv.request",
        "document.cv.create",
        "document.edit",
        "document.delete",
    ]


def test_needs_profile_items(client) -> None:
    uid = new_user()
    job_id = client.post("/jobs", headers=auth(uid), json={"text": JOB}).json()["job"]["id"]
    r = client.post(f"/jobs/{job_id}/documents", headers=auth(uid), json={"kind": "cv"})
    assert r.status_code == 422


def test_open_tasks_listed_per_job(client) -> None:
    """Sayfa yenilense de cevap bekleyen belge görevi arayüzde bulunabilmeli."""
    uid, job_id, _ = _setup(client)
    other = new_user()
    task = _request(client, uid, job_id, kind="email", language="tr")
    r = client.get(
        "/llm-tasks", headers=auth(uid), params={"job_id": job_id, "status": "awaiting_response"}
    )
    assert r.status_code == 200, r.text
    # En yeni önce; ilan ayrıştırma görevi de bu ilana bağlı olabilir
    assert r.json()[0]["id"] == task["id"]
    assert r.json()[0]["task"] == "generate_email"
    assert all(t["status"] == "awaiting_response" for t in r.json())
    assert client.get("/llm-tasks", headers=auth(uid), params={"status": "completed"}).json() == []
    # Başka kullanıcı göremez (RLS)
    assert client.get("/llm-tasks", headers=auth(other), params={"job_id": job_id}).json() == []


def test_download_docx_and_isolation(client) -> None:
    import io

    from docx import Document

    uid, job_id, _ = _setup(client)
    task = _request(client, uid, job_id, kind="cv", language="tr")
    assert _answer(client, uid, task["id"], cv_output()).status_code == 200
    doc_id = client.get(f"/jobs/{job_id}/documents", headers=auth(uid)).json()[0]["id"]

    r = client.get(f"/documents/{doc_id}/download", headers=auth(uid))
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/vnd.openxmlformats")
    assert 'filename="CV_TR.docx"' in r.headers["content-disposition"]
    text = "\n".join(p.text for p in Document(io.BytesIO(r.content)).paragraphs)
    # Ad ve iletişim bilgisi yalnızca indirilen dosyada (sunucuda çözülür)
    assert "Ada Lovelace" in text and "gizli@ornek.com" in text
    assert "API geliştirdi." in text and "Deneyim" in text

    # Başka kullanıcı indiremez (RLS)
    other = new_user()
    assert client.get(f"/documents/{doc_id}/download", headers=auth(other)).status_code == 404
    with psycopg.connect(DSN) as conn:
        n = conn.execute(
            "select count(*) from public.audit_log where user_id = %s and action = %s",
            (uid, "document.download"),
        ).fetchone()[0]
    assert n == 1
