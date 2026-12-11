"""Önerilen İlanlar: vektör yenileme, sıralama, keşif payı, 👍/👎 geri bildirim.

Gerçek model yüklenmez: sahte gömücü kelimeleri sabit boyutlara dağıtır, yeter ki aynı
kelimeleri paylaşan metinler birbirine daha yakın olsun.
"""

from __future__ import annotations

import hashlib
import math
import re
from datetime import date

import psycopg
import pytest
from helpers import DSN, api_client, auth, needs_db, new_user

from kerteriz.embedding import DIM, get_embedder
from kerteriz.recommendations import combine, pick, profile_text


class FakeEmbedder:
    model_name = "fake-bow"

    def __init__(self) -> None:
        self.calls: list[int] = []

    def embed(self, texts, kind):
        self.calls.append(len(texts))
        out = []
        for t in texts:
            v = [0.0] * DIM
            for w in re.findall(r"\w+", t.lower()):
                if w in {"query", "passage"}:
                    continue
                v[int(hashlib.md5(w.encode()).hexdigest(), 16) % DIM] += 1.0  # noqa: S324
            n = math.sqrt(sum(x * x for x in v)) or 1.0
            out.append([x / n for x in v])
        return out


# ---------------------------------------------------------------------------
# Saf fonksiyonlar
# ---------------------------------------------------------------------------
def test_combine_uses_landmark_and_pushes_down_disliked() -> None:
    assert combine(0.8, None, None, 0.5) == 0.8
    assert combine(0.8, 0.6, None, 0.5) == pytest.approx(0.7)
    # 👎 verilen ilana profilden çok benziyorsa aşağı iner
    assert combine(0.8, None, 0.9, 0.5) < 0.8
    assert combine(0.8, None, 0.5, 0.5) == 0.8


def test_pick_reserves_exploration_slots_stably() -> None:
    ranked = [{"id": f"j{i}"} for i in range(60)]
    a = pick(ranked, 15, 0.12, date(2026, 12, 11))
    b = pick(ranked, 15, 0.12, date(2026, 12, 11))
    assert len(a) == 15 and a == b
    explore = [r for r in a if r["is_exploration"]]
    assert len(explore) == 2
    assert [r["id"] for r in a[:13]] == [f"j{i}" for i in range(13)]
    assert all(int(r["id"][1:]) >= 13 for r in explore)
    # Aday azsa keşif yok, hepsi gösterilir
    few = pick(ranked[:5], 15, 0.12, date(2026, 12, 11))
    assert len(few) == 5 and not any(r["is_exploration"] for r in few)


def test_profile_text_has_no_name_or_contact() -> None:
    t = profile_text(
        {"full_name": "Ada Gizli", "target_roles": ["Backend"], "summary_tr": "Python"},
        [{"kind": "experience", "data": {"title": "Dev", "company": "Beta"}, "skills": ["SQL"]}],
    )
    assert "Backend" in t and "Dev @ Beta" in t and "SQL" in t
    assert "Ada" not in t


# ---------------------------------------------------------------------------
# Veritabanıyla uçtan uca
# ---------------------------------------------------------------------------
JOBS = {
    "py": "Backend Python geliştirici arıyoruz. Python, PostgreSQL, FastAPI. Uzaktan çalışma.",
    "py2": "Python backend mühendisi aranıyor: PostgreSQL, FastAPI ve API tasarımı deneyimi.",
    "chef": "Restoran mutfağı için aşçı arıyoruz. Mutfak deneyimi, yemek hazırlama, hijyen.",
    "nurse": "Özel hastane hemşire alımı. Hasta bakımı, gece nöbeti, sağlık sertifikası.",
}


@pytest.fixture
def fake():
    return FakeEmbedder()


@pytest.fixture
def client(fake):
    with api_client({get_embedder: lambda: fake}) as c:
        yield c


def _setup(client):
    uid = new_user()
    h = auth(uid)
    client.patch(
        "/profile",
        headers=h,
        json={"full_name": "Ada", "target_roles": ["Backend Python geliştirici"]},
    )
    client.post(
        "/profile/items",
        headers=h,
        json={"kind": "skill", "data": {"name": "PostgreSQL"}, "skills": ["Python", "FastAPI"]},
    )
    ids = {
        k: client.post("/jobs", headers=h, json={"text": t}).json()["job"]["id"]
        for k, t in JOBS.items()
    }
    return uid, h, ids


@needs_db
def test_refresh_rank_and_feedback(client, fake) -> None:
    uid, h, ids = _setup(client)

    r = client.get("/recommendations", headers=h).json()
    assert r["profile_ready"] is False and r["items"] == [] and r["not_embedded"] == 4

    r = client.post("/recommendations/refresh", headers=h)
    assert r.status_code == 200, r.text
    assert r.json() == {"embedded": 4, "remaining": 0, "model": "fake-bow"}
    # İkinci yenilemede değişmeyen ilanlar yeniden hesaplanmaz
    assert client.post("/recommendations/refresh", headers=h).json()["embedded"] == 0

    r = client.get("/recommendations", headers=h).json()
    assert r["profile_ready"] and r["candidates"] == 4 and r["not_embedded"] == 0
    order = [i["id"] for i in r["items"]]
    assert set(order[:2]) == {ids["py"], ids["py2"]}
    assert all(i["landmark_similarity"] is None for i in r["items"])

    # 👍 → landmark: listeden çıkar, referans listesine girer, diğerleri ona göre ölçülür
    r = client.put(f"/jobs/{ids['py']}/feedback", headers=h, json={"value": "up"})
    assert r.status_code == 200 and r.json()["value"] == "up"
    rec = client.get("/recommendations", headers=h).json()
    assert [lm["job_id"] for lm in rec["landmarks"]] == [ids["py"]]
    assert ids["py"] not in [i["id"] for i in rec["items"]]
    top = rec["items"][0]
    assert top["id"] == ids["py2"] and top["landmark_similarity"] is not None
    assert top["nearest_landmark_title"]

    # 👎 → listeden çıkar; geri al → geri gelir
    client.put(f"/jobs/{ids['chef']}/feedback", headers=h, json={"value": "down"})
    rec = client.get("/recommendations", headers=h).json()
    assert ids["chef"] not in [i["id"] for i in rec["items"]] and rec["candidates"] == 2
    assert client.get(f"/jobs/{ids['chef']}/feedback", headers=h).json()["value"] == "down"
    client.put(f"/jobs/{ids['chef']}/feedback", headers=h, json={"value": None})
    assert client.get(f"/jobs/{ids['chef']}/feedback", headers=h).json()["value"] is None
    # 👍 ↔ 👎 geçişi landmark'ı kaldırır
    client.put(f"/jobs/{ids['py']}/feedback", headers=h, json={"value": "down"})
    rec = client.get("/recommendations", headers=h).json()
    assert rec["landmarks"] == [] and rec["candidates"] == 3

    with psycopg.connect(DSN) as conn:
        kinds = [
            k
            for (k,) in conn.execute(
                "select kind::text from public.feedback where user_id = %s order by created_at",
                (uid,),
            ).fetchall()
        ]
    assert sorted(kinds) == ["landmark_added", "landmark_removed", "not_interested"]

    # Başka kullanıcı bu ilana geri bildirim veremez (RLS)
    other = auth(new_user())
    r = client.put(f"/jobs/{ids['py2']}/feedback", headers=other, json={"value": "up"})
    assert r.status_code == 404


@needs_db
def test_refresh_needs_profile(client) -> None:
    h = auth(new_user())
    r = client.post("/recommendations/refresh", headers=h)
    assert r.status_code == 422
