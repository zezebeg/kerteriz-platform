"""Gerekçeli uyum skoru (Sürüm 1).

`POST /jobs/score`: seçili ilanlar (en fazla 10) için `score_match` görevi açar. İstemde
profil ve ilan metinleri; iletişim bilgileri ASLA isteme girmez.
Cevap gelince her ilan için `match_scores` satırı eklenir (geçmiş tutulur):
  * Bileşen puanlarını model verir; toplamı veritabanı hesaplar (`total_score`).
  * Karar (öner / sen bak / atla) uygulamada, kullanıcının eşiklerine göre verilir.
    İlanda açık bir engel (blocker) varsa karar en fazla "sen bak" olur: engeli kullanıcı tartar.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Annotated
from uuid import UUID

import psycopg
from fastapi import APIRouter, HTTPException, status
from psycopg.rows import dict_row
from pydantic import BaseModel, ConfigDict, Field

from kerteriz.auth import CurrentUser
from kerteriz.deps import UserDB
from kerteriz.llm import LLMOutputError
from kerteriz.llm.contracts import jobs_block, salvage_array, validate_data, validate_output
from kerteriz.llm_tasks import Progress, TaskOut, create_task, on_progress

router = APIRouter(tags=["scoring"])

MAX_JOBS_PER_TASK = 50
SCORE_KEYS = ("required_skills", "role", "seniority", "preferred_skills", "location", "language")


class ScoreRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    job_ids: Annotated[list[UUID], Field(min_length=1, max_length=MAX_JOBS_PER_TASK)]


class ScoreOut(BaseModel):
    job_id: UUID
    total_score: int | None
    verdict: str | None
    scores: dict[str, int | None]
    matched_skills: list[str]
    missing_skills: list[str]
    blockers: list[str]
    reasoning: str | None
    scored_at: datetime


def decide_verdict(total: int, blockers: list[str], recommend: int, review: int) -> str:
    verdict = "recommend" if total >= recommend else "review" if total >= review else "skip"
    if blockers and verdict == "recommend":
        verdict = "review"
    return verdict


def fmt_dates(item: dict) -> str:
    start, end = item["start_date"], item["end_date"]
    if not start and not end:
        return ""
    return f" ({start or '?'} – {end or 'halen'})"


async def build_profile_block(db: psycopg.AsyncConnection) -> str:
    async with db.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            "select full_name, headline_tr, headline_en, summary_tr, summary_en, target_roles, "
            "target_locations, remote_preference::text, hard_constraints from public.profiles"
        )
        p = await cur.fetchone()
        await cur.execute(
            "select kind::text, data, text_tr, text_en, skills, start_date, end_date "
            "from public.profile_items order by kind, sort_order, created_at"
        )
        items = await cur.fetchall()
    if p is None or (not items and not p["target_roles"]):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Önce profili doldur: en az bir hedef rol ya da profil öğesi gerekli.",
        )
    lines = [
        f"Başlık: {p['headline_tr'] or p['headline_en'] or '-'}",
        f"Hedef roller: {', '.join(p['target_roles']) or '-'}",
        f"Konum tercihleri: {', '.join(p['target_locations']) or '-'}",
        f"Çalışma şekli tercihi: {p['remote_preference']}",
    ]
    if p["hard_constraints"]:
        lines.append(f"Kesin kriterler: {json.dumps(p['hard_constraints'], ensure_ascii=False)}")
    if summary := (p["summary_tr"] or p["summary_en"]):
        lines.append(f"Özet: {summary}")
    for it in items:
        data = it["data"] or {}
        head = " @ ".join(
            x for x in (data.get("title"), data.get("organization") or data.get("company")) if x
        )
        text = it["text_tr"] or it["text_en"] or ""
        skills = f" | beceriler: {', '.join(it['skills'])}" if it["skills"] else ""
        lines.append(f"- [{it['kind']}] {head}{fmt_dates(it)} {text}{skills}".rstrip())
    # Ad soyad ve iletişim bilgisi bilerek eklenmez: puanlama için gereksiz kişisel veri.
    return "\n".join(lines)


@router.post("/jobs/score", status_code=status.HTTP_201_CREATED)
async def score_jobs(body: ScoreRequest, user: CurrentUser, db: UserDB) -> TaskOut:
    job_ids = list(dict.fromkeys(body.job_ids))
    async with db.cursor(row_factory=dict_row) as cur:
        await cur.execute("select id, raw_text from public.jobs where id = any(%s)", (job_ids,))
        rows = {r["id"]: r for r in await cur.fetchall()}
    if missing := [str(j) for j in job_ids if j not in rows]:
        raise HTTPException(status.HTTP_404_NOT_FOUND, {"message": "İlan yok", "job_ids": missing})
    if empty := [str(j) for j in job_ids if not rows[j]["raw_text"]]:
        raise HTTPException(422, {"message": "İlan metni yok", "job_ids": empty})

    refs = {f"J{i}": str(job_id) for i, job_id in enumerate(job_ids, 1)}
    return await create_task(
        db, user, "score_match", await _prompt_vars(db, refs), {"refs": refs}, job_ids=job_ids
    )


def _ref_order(ref: str) -> int:
    return int(ref[1:])


async def _prompt_vars(db: psycopg.AsyncConnection, refs: dict[str, str]) -> dict[str, str]:
    """İstem değişkenleri; ilan metinleri TAM (kısaltma yok), J1, J2, … sırasıyla."""
    cur = await db.execute(
        "select id::text, raw_text from public.jobs where id = any(%s::uuid[])",
        (list(refs.values()),),
    )
    texts = dict(await cur.fetchall())
    ordered = sorted((r for r in refs if texts.get(refs[r])), key=_ref_order)
    return {
        "profile_block": await build_profile_block(db),
        "jobs_block": jobs_block([(r, texts[refs[r]]) for r in ordered]),
    }


_LATEST = """
select job_id, total_score, verdict::text, score_required_skills, score_role, score_seniority,
       score_preferred_skills, score_location, score_language, matched_skills, missing_skills,
       blockers, reasoning, scored_at
from public.match_scores where job_id = %s order by scored_at desc, id limit 1
"""


@router.get("/jobs/{job_id}/score")
async def get_score(job_id: UUID, db: UserDB) -> ScoreOut:
    async with db.cursor(row_factory=dict_row) as cur:
        await cur.execute(_LATEST, (job_id,))
        row = await cur.fetchone()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Bu ilan henüz puanlanmadı")
    return ScoreOut(
        **{k: v for k, v in row.items() if not k.startswith("score_")},
        scores={k: row[f"score_{k}"] for k in SCORE_KEYS},
    )


@on_progress("score_match")
async def _score_progress(
    db: psycopg.AsyncConnection,
    user: dict,
    task_id: UUID,
    input_: dict,
    prev_output: dict | None,
    raw: str,
) -> Progress:
    """Cevaptaki TAM ve şemaya uyan değerlendirmeleri kaydeder; eksik kalan ilanlar için
    yeni istem değişkenleri döner. Kesik cevabın son (yarım) öğesi atılır; hiçbir öğe
    onarılmaz. Görevde olmayan bir referans gelirse cevap bütünüyle reddedilir
    (başka bir sohbetten yapıştırılmış olabilir)."""
    refs: dict[str, str] = input_["refs"]
    done: set[str] = set(input_.get("done", []))
    notes: list[str] = []
    try:
        candidates = validate_output("score_match", raw)["items"]
    except LLMOutputError:
        candidates = salvage_array(raw, "items")
        if not candidates:
            raise
        notes.append("Cevabın bir kısmı alınamadı (yarıda kesilmiş ya da hatalı öğe)")

    unknown = sorted(
        {str(c.get("job_ref")) for c in candidates if isinstance(c, dict)} - set(refs),
    )
    if unknown:
        raise LLMOutputError(
            [f"İlan referansları uyuşmuyor: beklenen {sorted(refs, key=_ref_order)}, "
             f"gelen {unknown}"]
        )  # fmt: skip

    cur = await db.execute("select id::text from public.jobs where id = any(%s::uuid[])",
                           (list(refs.values()),))  # fmt: skip
    existing = {r[0] for r in await cur.fetchall()}
    accepted: dict[str, dict] = {}
    for c in candidates:
        try:
            validate_data("score_match", {"task": "score_match", "items": [c]})
        except LLMOutputError as exc:
            notes.append(f"{c.get('job_ref', '?')}: {exc.problems[0]}")
            continue
        ref = c["job_ref"]
        if ref not in done and ref not in accepted and refs[ref] in existing:
            accepted[ref] = c
    if not accepted:
        raise LLMOutputError(notes or ["Yeni puanlanan ilan yok; kalan ilanları değerlendir"])

    cur = await db.execute("select threshold_recommend, threshold_review from public.user_settings")
    recommend, review = await cur.fetchone() or (70, 50)
    for ref, item in accepted.items():
        s = item["scores"]
        total = sum(s[k] for k in SCORE_KEYS)
        await db.execute(
            "insert into public.match_scores (user_id, job_id, score_required_skills, score_role, "
            "score_seniority, score_preferred_skills, score_location, score_language, "
            "matched_skills, missing_skills, blockers, reasoning, verdict, llm_task_id) "
            "values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (
                user["sub"],
                refs[ref],
                *(s[k] for k in SCORE_KEYS),
                item["matched_skills"],
                item["missing_skills"],
                item["blockers"],
                item["reasoning"],
                decide_verdict(total, item["blockers"], recommend, review),
                task_id,
            ),
        )

    # Silinmiş ilanlar beklenmez; tamamlanmış sayılır.
    done |= set(accepted) | {r for r, j in refs.items() if j not in existing}
    items = [*(prev_output or {}).get("items", []), *accepted.values()]
    remaining = {r: j for r, j in refs.items() if r not in done}
    return Progress(
        input={**input_, "done": sorted(done, key=_ref_order)},
        output={"task": "score_match", "items": items},
        variables=await _prompt_vars(db, remaining) if remaining else None,
        notes=notes,
    )
