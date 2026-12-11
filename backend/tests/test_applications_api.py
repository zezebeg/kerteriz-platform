"""Başvuru takibi: durumlar, tetikleyicilerin kurduğu geçmiş ve hatırlatıcılar."""

from __future__ import annotations

import psycopg
import pytest
from helpers import DSN, api_client, auth, needs_db, new_user

pytestmark = needs_db

JOB = "Acme A.Ş. İzmir için Backend Geliştirici arıyor. Zorunlu: Python, PostgreSQL, 3 yıl."


@pytest.fixture
def client():
    with api_client() as c:
        yield c


def _job(client, uid, suffix=""):
    r = client.post("/jobs", headers=auth(uid), json={"text": JOB + suffix})
    return r.json()["job"]["id"]


def test_lifecycle_history_and_reminders(client) -> None:
    uid = new_user()
    h = auth(uid)
    job_id = _job(client, uid)
    r = client.post("/applications", headers=h, json={"job_id": job_id, "notes": "Referans: Ali"})
    assert r.status_code == 201, r.text
    app = r.json()
    assert app["status"] == "saved" and app["applied_at"] is None
    assert app["job_snapshot"]["raw_text"] == JOB and app["next_reminder_at"] is None

    app = client.patch(f"/applications/{app['id']}", headers=h, json={"status": "applied"}).json()
    assert app["applied_at"] and app["next_reminder_at"]  # varsayılan 10 gün sonra
    assert [(x["from_status"], x["to_status"]) for x in app["history"]] == [
        (None, "saved"),
        ("saved", "applied"),
    ]
    reminders = client.get("/reminders", headers=h).json()
    assert len(reminders) == 1 and reminders[0]["reason"] == "applied"
    assert reminders[0]["title"] is None  # ilan henüz ayrıştırılmadı
    assert client.get("/reminders?due=true", headers=h).json() == []

    # Mülakata geçince eski hatırlatıcı kapanır, yenisi kurulur
    client.patch(f"/applications/{app['id']}", headers=h, json={"status": "interview"})
    pending = client.get("/reminders", headers=h).json()
    assert [r["reason"] for r in pending] == ["interview"]

    # Teklif: bekleyen hatırlatıcı kalmaz
    client.patch(f"/applications/{app['id']}", headers=h, json={"status": "offer"})
    assert client.get("/reminders", headers=h).json() == []


def test_due_reminder_listed_and_resolved(client) -> None:
    uid = new_user()
    h = auth(uid)
    app_id = client.post(
        "/applications", headers=h, json={"job_id": _job(client, uid), "status": "applied"}
    ).json()["id"]
    with psycopg.connect(DSN) as conn:  # zamanı gelmiş gibi yap
        conn.execute(
            "update public.reminders set due_at = now() - interval '1 day' "
            "where application_id = %s",
            (app_id,),
        )
    due = client.get("/reminders?due=true", headers=h).json()
    assert len(due) == 1
    rid = due[0]["id"]
    assert client.patch(f"/reminders/{rid}", headers=h, json={"status": "done"}).status_code == 204
    assert client.get("/reminders?due=true", headers=h).json() == []
    assert client.patch(f"/reminders/{rid}", headers=h, json={"status": "done"}).status_code == 404


def test_duplicate_filter_and_delete(client) -> None:
    uid = new_user()
    h = auth(uid)
    j1, j2 = _job(client, uid), _job(client, uid, " İkinci ilan.")
    a1 = client.post("/applications", headers=h, json={"job_id": j1}).json()["id"]
    client.post("/applications", headers=h, json={"job_id": j2, "status": "applied"})
    assert client.post("/applications", headers=h, json={"job_id": j1}).status_code == 409

    assert [a["job_id"] for a in client.get("/applications?status=applied", headers=h).json()] == [
        j2
    ]
    assert len(client.get("/applications", headers=h).json()) == 2
    assert client.delete(f"/applications/{a1}", headers=h).status_code == 204
    assert client.get(f"/applications/{a1}", headers=h).status_code == 404


def test_isolation(client) -> None:
    a, b = new_user(), new_user()
    job_id = _job(client, a)
    app_id = client.post(
        "/applications", headers=auth(a), json={"job_id": job_id, "status": "applied"}
    ).json()["id"]
    # B, A'nın ilanına başvuru açamaz, başvurusunu ve hatırlatıcısını göremez
    assert client.post("/applications", headers=auth(b), json={"job_id": job_id}).status_code == 404
    assert client.get(f"/applications/{app_id}", headers=auth(b)).status_code == 404
    r = client.patch(f"/applications/{app_id}", headers=auth(b), json={"status": "rejected"})
    assert r.status_code == 404
    assert client.get("/reminders", headers=auth(b)).json() == []


@pytest.mark.parametrize(
    "payload",
    [{"status": "kazandim"}, {"status": None}, {"user_id": "x"}, {"applied_at": "2020-01-01"}],
    ids=["gecersiz-durum", "null-durum", "user_id", "applied_at-elle"],
)
def test_bad_patch_rejected(client, payload) -> None:
    uid = new_user()
    app_id = client.post(
        "/applications", headers=auth(uid), json={"job_id": _job(client, uid)}
    ).json()["id"]
    r = client.patch(f"/applications/{app_id}", headers=auth(uid), json=payload)
    assert r.status_code == 422
