"""Önerilen İlanlar: embedding ön sıralaması + keşif payı + 👍/👎 geri bildirim (Sürüm 2 hunisi).

Huni: kart toplama → tekrar ayıklama (scans.py, parmak izi) → embedding
sıralama (burada) → ilk ~N ilan için LLM (mevcut toplu `score_match`, arayüzdeki düğme).

- `POST /recommendations/refresh`: profilin ve vektörü eksik/eski ilanların vektörünü hesaplar.
  Model çalışırken veritabanı işlemi AÇIK TUTULMAZ (oku → hesapla → yaz, ayrı kısa işlemler).
  Bir çağrıda en çok `REFRESH_LIMIT` ilan (~25 sn); kalan varsa arayüz tekrar çağırır.
- `GET /recommendations`: sıralama pgvector ile veritabanında, kullanıcının RLS'li işleminde.
  benzerlik = w_profil·profil + w_landmark·en yakın landmark (landmark yoksa yalnızca profil);
  👎 verilen bir ilana profilden daha çok benzeyen ilan aşağı itilir.
  İlk N'in `exploration_ratio` kadarı "keşif": sıralamada hemen aşağıda kalanlardan, gün
  boyunca sabit kalan bir seçim. Böylece liste hep aynı türe kapanmaz.
- `PUT /jobs/{id}/feedback`: 👍 = landmark (referans ilan), 👎 = ilgilenmiyorum, null = geri al.
  Her değişiklik `feedback` tablosuna kalibrasyon kaydı olarak düşer.

Benzerlik puanı yalnızca ön sıralamadır; `match_scores`'a yazılmaz (orada "güncel skor = en
son satır" kuralı LLM skorunu gölgelerdi).
"""

from __future__ import annotations

import asyncio
import hashlib
from datetime import UTC, date, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel, ConfigDict

from kerteriz.auth import CurrentUser
from kerteriz.db import user_transaction
from kerteriz.deps import UserDB, get_pool
from kerteriz.embedding import Embedder, get_embedder, to_pgvector
from kerteriz.profile import audit

router = APIRouter(tags=["recommendations"])

REFRESH_LIMIT = 100  # ~0,25 sn/ilan (i5, CPU): çağrı başına ~25 sn
JOB_TEXT_CHARS = 2000
DEFAULTS = {"llm_top_n": 15, "exploration_ratio": 0.12, "weight_profile": 0.5}

Pool = Annotated[AsyncConnectionPool, Depends(get_pool)]
EmbedderDep = Annotated[Embedder, Depends(get_embedder)]


# ---------------------------------------------------------------------------
# Metinler
# ---------------------------------------------------------------------------
def profile_text(p: dict, items: list[dict]) -> str:
    """İletişim bilgisi ve ad GİRMEZ; yalnızca puanlamada kullanılan açık alanlar."""
    parts = [
        ("Hedef roller: " + ", ".join(p["target_roles"])) if p.get("target_roles") else "",
        p.get("headline_tr") or "",
        p.get("headline_en") or "",
        p.get("summary_tr") or "",
        p.get("summary_en") or "",
    ]
    skills: list[str] = []
    for it in items:
        d = it.get("data") or {}
        if it["kind"] == "experience":
            parts.append(f"{d.get('title', '')} @ {d.get('company', '')}")
        elif it["kind"] in ("project", "certification", "education"):
            parts.append(str(d.get("title") or d.get("name") or d.get("degree") or ""))
        parts.append(it.get("text_tr") or it.get("text_en") or "")
        skills += it.get("skills") or []
        if it["kind"] == "skill" and d.get("name"):
            skills.append(str(d["name"]))
    if skills:
        parts.append("Beceriler: " + ", ".join(dict.fromkeys(skills)))
    return "\n".join(x.strip() for x in parts if x and x.strip())


def job_text(j: dict) -> str:
    head = " · ".join(x for x in (j.get("title"), j.get("company"), j.get("location")) if x)
    skills = ", ".join((j.get("required_skills") or []) + (j.get("preferred_skills") or []))
    body = j.get("raw_text") or j.get("description_snippet") or ""
    return "\n".join(x for x in (head, skills, body[:JOB_TEXT_CHARS]) if x)


# ---------------------------------------------------------------------------
# Sıralama (saf fonksiyonlar; birim testli)
# ---------------------------------------------------------------------------
def combine(
    profile_sim: float,
    landmark_sim: float | None,
    disliked_sim: float | None,
    weight_profile: float,
) -> float:
    score = (
        profile_sim
        if landmark_sim is None
        else weight_profile * profile_sim + (1 - weight_profile) * landmark_sim
    )
    if disliked_sim is not None and disliked_sim > score:
        score -= 0.5 * (disliked_sim - score)
    return score


def pick(ranked: list[dict], top_n: int, exploration_ratio: float, day: date) -> list[dict]:
    """İlk (N - k) ilan + aşağıdaki havuzdan günlük sabit k keşif ilanı."""
    k = min(round(top_n * exploration_ratio), max(len(ranked) - top_n, 0)) if top_n > 1 else 0
    head = [dict(r, is_exploration=False) for r in ranked[: top_n - k]]
    pool = ranked[top_n - k : top_n - k + 3 * top_n]
    salt = day.isoformat()
    pool = sorted(pool, key=lambda r: hashlib.sha256(f"{r['id']}:{salt}".encode()).hexdigest())
    return head + [dict(r, is_exploration=True) for r in pool[:k]]


# ---------------------------------------------------------------------------
# Modeller
# ---------------------------------------------------------------------------
class RefreshOut(BaseModel):
    embedded: int
    remaining: int
    model: str


class RecommendationOut(BaseModel):
    id: UUID
    title: str | None
    company: str | None
    location: str | None
    url: str | None
    similarity: float
    profile_similarity: float
    landmark_similarity: float | None
    nearest_landmark_title: str | None
    is_exploration: bool
    total_score: int | None
    verdict: str | None
    reasoning: str | None


class LandmarkOut(BaseModel):
    job_id: UUID
    title: str | None
    company: str | None


class RecommendationsOut(BaseModel):
    items: list[RecommendationOut]
    landmarks: list[LandmarkOut]
    candidates: int
    not_embedded: int
    profile_ready: bool
    top_n: int


class FeedbackIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: Literal["up", "down"] | None


class FeedbackOut(BaseModel):
    job_id: UUID
    value: Literal["up", "down"] | None


# ---------------------------------------------------------------------------
# Uç noktalar
# ---------------------------------------------------------------------------
@router.post("/recommendations/refresh")
async def refresh(user: CurrentUser, pool: Pool, embedder: EmbedderDep) -> RefreshOut:
    # 1) Metinleri oku (kısa işlem)
    async with pool.connection() as conn, user_transaction(conn, user) as db:
        async with db.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                "select target_roles, headline_tr, headline_en, summary_tr, summary_en "
                "from public.profiles"
            )
            prof = await cur.fetchone()
            await cur.execute(
                "select kind::text, data, text_tr, text_en, skills from public.profile_items "
                "order by kind, sort_order"
            )
            items = await cur.fetchall()
            await cur.execute(
                "select id, title, company, location, required_skills, preferred_skills, "
                "raw_text, description_snippet from public.jobs "
                "where embedding is null or embedded_at < updated_at or embedding_model <> %s "
                "order by first_seen_at desc limit %s",
                (embedder.model_name, REFRESH_LIMIT + 1),
            )
            jobs = await cur.fetchall()
    ptext = profile_text(prof, items) if prof else ""
    if not ptext:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Önce profili doldur: en az bir hedef rol ya da profil öğesi gerekli.",
        )
    batch = jobs[:REFRESH_LIMIT]

    # 2) Vektörleri hesapla (bağlantı tutulmadan; model CPU'da, ayrı iş parçacığında)
    def work() -> tuple[list[float], list[list[float]]]:
        p = embedder.embed([ptext], "query")[0]
        js = embedder.embed([job_text(j) for j in batch], "passage") if batch else []
        return p, js

    try:
        pvec, jvecs = await asyncio.to_thread(work)
    except Exception as exc:  # model inemedi / açılamadı
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            f"Anlam modeli çalıştırılamadı: {type(exc).__name__}. İnternet bağlantısını "
            "kontrol edip tekrar dene (model ilk seferde bir kez iner).",
        ) from exc

    # 3) Yaz (kısa işlem). embedded_at = updated_at = now(): kayıt bir sonraki sefer eski sayılmaz.
    async with pool.connection() as conn, user_transaction(conn, user) as db:
        await db.execute(
            "update public.profiles set embedding = %s::extensions.vector, "
            "embedding_model = %s, embedded_at = now()",
            (to_pgvector(pvec), embedder.model_name),
        )
        async with db.cursor() as cur:
            await cur.executemany(
                "update public.jobs set embedding = %s::extensions.vector, "
                "embedding_model = %s, embedded_at = now() where id = %s",
                [
                    (to_pgvector(v), embedder.model_name, j["id"])
                    for j, v in zip(batch, jvecs, strict=True)
                ],
            )
        await audit(db, user, "recommendations.refresh")
    return RefreshOut(
        embedded=len(batch),
        remaining=max(len(jobs) - len(batch), 0),
        model=embedder.model_name,
    )


_RANK_SQL = """
with p as (select embedding from public.profiles where embedding is not null),
excluded as (
  select job_id from public.feedback where kind = 'not_interested'
  union select job_id from public.applications
  union select job_id from public.landmarks
),
lm as (
  select j.id, coalesce(j.title, left(j.raw_text, 80)) as title, j.embedding
  from public.landmarks l
  join public.jobs j on j.id = l.job_id where j.embedding is not null
),
dis as (
  select distinct j.id, j.embedding from public.feedback f
  join public.jobs j on j.id = f.job_id
  where f.kind = 'not_interested' and j.embedding is not null
)
select j.id, j.title, j.company, j.location,
  (select s.url from public.job_sightings s where s.job_id = j.id and s.url is not null
     order by s.seen_at desc limit 1) as url,
  1 - (j.embedding OPERATOR(extensions.<=>) p.embedding) as profile_similarity,
  lmx.sim as landmark_similarity, lmx.title as nearest_landmark_title,
  (select max(1 - (j.embedding OPERATOR(extensions.<=>) d.embedding)) from dis d)
    as disliked_similarity
from public.jobs j
cross join p
left join lateral (
  select lm.title, 1 - (j.embedding OPERATOR(extensions.<=>) lm.embedding) as sim from lm
  order by j.embedding OPERATOR(extensions.<=>) lm.embedding limit 1
) lmx on true
where j.embedding is not null and j.id not in (select job_id from excluded)
"""

_SCORE_SQL = """
select distinct on (job_id) job_id, total_score, verdict::text, reasoning
from public.match_scores where job_id = any(%s) and total_score is not null
order by job_id, scored_at desc, id
"""


@router.get("/recommendations")
async def recommendations(db: UserDB) -> RecommendationsOut:
    async with db.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            "select llm_top_n, exploration_ratio, weight_profile from public.user_settings"
        )
        st = await cur.fetchone() or DEFAULTS
        await cur.execute("select embedding is not null as ready from public.profiles")
        prof = await cur.fetchone()
        await cur.execute("select count(*) as n from public.jobs where embedding is null")
        not_embedded = (await cur.fetchone())["n"]
        await cur.execute(
            "select j.id as job_id, coalesce(j.title, left(j.raw_text, 80)) as title, j.company "
            "from public.landmarks l "
            "join public.jobs j on j.id = l.job_id order by l.created_at desc"
        )
        landmarks = [LandmarkOut(**r) for r in await cur.fetchall()]
        rows: list[dict] = []
        if prof and prof["ready"]:
            await cur.execute(_RANK_SQL)
            rows = await cur.fetchall()
        for r in rows:
            r["similarity"] = combine(
                r["profile_similarity"],
                r["landmark_similarity"],
                r["disliked_similarity"],
                st["weight_profile"],
            )
        rows.sort(key=lambda r: r["similarity"], reverse=True)
        top_n = st["llm_top_n"]
        chosen = pick(rows, top_n, st["exploration_ratio"], datetime.now(UTC).date())
        scores: dict = {}
        if chosen:
            await cur.execute(_SCORE_SQL, ([r["id"] for r in chosen],))
            scores = {s["job_id"]: s for s in await cur.fetchall()}
    empty = {"total_score": None, "verdict": None, "reasoning": None}
    return RecommendationsOut(
        items=[
            RecommendationOut(
                **{k: v for k, v in r.items() if k != "disliked_similarity"},
                **{k: v for k, v in scores.get(r["id"], empty).items() if k != "job_id"},
            )
            for r in chosen
        ],
        landmarks=landmarks,
        candidates=len(rows),
        not_embedded=not_embedded,
        profile_ready=bool(prof and prof["ready"]),
        top_n=top_n,
    )


async def _current_score(db, job_id: UUID) -> tuple[int | None, str | None]:
    cur = await db.execute(
        "select total_score, verdict from public.match_scores where job_id = %s "
        "and total_score is not null order by scored_at desc, id limit 1",
        (job_id,),
    )
    row = await cur.fetchone()
    return (row[0], row[1]) if row else (None, None)


@router.put("/jobs/{job_id}/feedback")
async def set_feedback(
    job_id: UUID, body: FeedbackIn, user: CurrentUser, db: UserDB
) -> FeedbackOut:
    cur = await db.execute("select 1 from public.jobs where id = %s", (job_id,))
    if not await cur.fetchone():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "İlan bulunamadı")
    uid = user["sub"]
    score, verdict = await _current_score(db, job_id)

    async def log(kind: str) -> None:
        await db.execute(
            "insert into public.feedback (user_id, job_id, kind, score_at_decision, "
            "verdict_at_decision) values (%s, %s, %s::public.feedback_kind, %s, %s)",
            (uid, job_id, kind, score, verdict),
        )

    cur = await db.execute("delete from public.landmarks where job_id = %s", (job_id,))
    had_landmark = cur.rowcount > 0
    cur = await db.execute(
        "delete from public.feedback where job_id = %s and kind = 'not_interested'", (job_id,)
    )
    if body.value == "up":
        await db.execute(
            "insert into public.landmarks (user_id, job_id) values (%s, %s)", (uid, job_id)
        )
        if not had_landmark:
            await log("landmark_added")
    else:
        if had_landmark:
            await log("landmark_removed")
        if body.value == "down":
            await log("not_interested")
    await audit(db, user, "feedback.set", job_id)
    return FeedbackOut(job_id=job_id, value=body.value)


@router.get("/jobs/{job_id}/feedback")
async def get_feedback(job_id: UUID, db: UserDB) -> FeedbackOut:
    cur = await db.execute(
        "select exists(select 1 from public.landmarks where job_id = %s), "
        "exists(select 1 from public.feedback where job_id = %s and kind = 'not_interested')",
        (job_id, job_id),
    )
    up, down = await cur.fetchone()
    return FeedbackOut(job_id=job_id, value="up" if up else "down" if down else None)
