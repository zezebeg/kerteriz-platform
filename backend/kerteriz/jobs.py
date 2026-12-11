"""İlan ekleme ve ayrıştırma (Sürüm 1: manuel kaynak).

`POST /jobs`: kullanıcı ilan metnini (ve isterse bağlantısını) yapıştırır → ilan kaydı +
`job_sightings` (kaynak 'manual') → `parse_job` LLM görevi. Görev tamamlanınca alanlar
(başlık, şirket, beceriler...) ilana yazılır.

Bağlantıdan otomatik metin çekme bilerek YOK: sunucunun kullanıcı verdiği adrese istek
atması (SSRF) ayrı bir adaptör ve korumalar ister. Bağlantı yalnızca kayıt için saklanır.
İlan metni GÜVENİLMEYEN veridir; isteme yalnızca `<ilan>` bloğunda girer.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any
from uuid import UUID

import psycopg
from fastapi import APIRouter, HTTPException, Query, Response, status
from psycopg import sql
from psycopg.rows import dict_row
from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field

from kerteriz.auth import CurrentUser
from kerteriz.deps import UserDB
from kerteriz.llm import LLMOutputError
from kerteriz.llm.contracts import jobs_block
from kerteriz.llm_tasks import TaskOut, create_task, on_complete
from kerteriz.profile import audit
from kerteriz.sources.base import SENIOR_PG_PATTERN

router = APIRouter(prefix="/jobs", tags=["jobs"])

MAX_JOB_CHARS = 50_000


def _normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold()
    return re.sub(r"\W+", " ", text).strip()


def text_fingerprint(text: str) -> str:
    return "text:" + hashlib.sha256(_normalize(text).encode()).hexdigest()[:32]


def structured_fingerprint(company: str | None, title: str | None, location: str | None) -> str:
    """Şema: normalize(company + title + location). Eksik alan varsa üretilmez."""
    if not company or not title:
        return ""
    key = " | ".join(_normalize(x or "") for x in (company, title, location))
    return "job:" + hashlib.sha256(key.encode()).hexdigest()[:32]


class JobIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: Annotated[str, Field(min_length=50, max_length=MAX_JOB_CHARS)]
    url: AnyHttpUrl | None = None


class JobSummary(BaseModel):
    id: UUID
    total_score: int | None = None  # en son uyum skoru (yoksa null)
    verdict: str | None = None
    title: str | None
    company: str | None
    location: str | None
    remote_type: str
    seniority: str | None
    parsed_at: datetime | None
    created_at: datetime
    sources: list[str] = []  # ilanın görüldüğü kaynaklar (manual, greenhouse, jooble...)


class JobOut(JobSummary):
    required_skills: list[str]
    preferred_skills: list[str]
    min_experience_years: Decimal | None
    language: str | None
    apply_email: str | None
    raw_text: str | None
    urls: list[str]


class JobCreated(BaseModel):
    job: JobOut
    llm_task: TaskOut


_SUMMARY = sql.SQL(
    "j.id, j.title, j.company, j.location, j.remote_type::text, j.seniority, j.parsed_at, "
    "j.created_at, ms.total_score, ms.verdict::text as verdict, "
    "coalesce((select array_agg(distinct s.source_id) from public.job_sightings s "
    "where s.job_id = j.id), '{}') as sources"
)
_DETAIL = _SUMMARY + sql.SQL(
    ", j.required_skills, j.preferred_skills, j.min_experience_years, "
    "j.language::text, j.apply_email, j.raw_text, "
    "coalesce((select array_agg(s.url order by s.seen_at) from public.job_sightings s "
    "where s.job_id = j.id and s.url is not null), '{}') as urls"
)


_LATEST_SCORE = sql.SQL(
    "left join lateral (select total_score, verdict from public.match_scores m "
    "where m.job_id = j.id order by m.scored_at desc, m.id limit 1) ms on true"
)


async def _get_job(db: psycopg.AsyncConnection, job_id: UUID) -> JobOut | None:
    async with db.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            sql.SQL("select {} from public.jobs j {} where j.id = %s").format(
                _DETAIL, _LATEST_SCORE
            ),
            (job_id,),
        )
        row = await cur.fetchone()
    return JobOut(**row) if row else None


@router.post("", status_code=status.HTTP_201_CREATED)
async def add_job(body: JobIn, user: CurrentUser, db: UserDB) -> JobCreated:
    text = body.text.strip()
    fp = text_fingerprint(text)
    cur = await db.execute("select id from public.jobs where fingerprint = %s", (fp,))
    if existing := await cur.fetchone():
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {"message": "Bu ilan zaten ekli", "job_id": str(existing[0])},
        )
    cur = await db.execute(
        "insert into public.jobs (user_id, fingerprint, raw_text) values (%s, %s, %s) returning id",
        (user["sub"], fp, text),
    )
    job_id = (await cur.fetchone())[0]
    await db.execute(
        "insert into public.job_sightings (user_id, job_id, source_id, url) "
        "values (%s, %s, 'manual', %s)",
        (user["sub"], job_id, str(body.url) if body.url else None),
    )
    await audit(db, user, "job.create", job_id)
    task = await create_task(
        db,
        user,
        "parse_job",
        {"jobs_block": jobs_block([("J1", text)])},
        {"refs": {"J1": str(job_id)}},
        job_ids=[job_id],
    )
    return JobCreated(job=await _get_job(db, job_id), llm_task=task)


class JobPage(BaseModel):
    items: list[JobSummary]
    total: int  # filtreye uyan toplam ilan (sayfalama için)


@router.get("")
async def list_jobs(
    db: UserDB,
    limit: Annotated[int, Query(ge=1, le=200)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
    source: Annotated[str | None, Query(max_length=40)] = None,
    hide_senior: bool = False,
) -> JobPage:
    conds, params = [sql.SQL("true")], []
    if source:
        conds.append(
            sql.SQL(
                "exists (select 1 from public.job_sightings s "
                "where s.job_id = j.id and s.source_id = %s)"
            )
        )
        params.append(source)
    if hide_senior:
        conds.append(sql.SQL("coalesce(j.title, '') !~* %s"))
        params.append(SENIOR_PG_PATTERN)
    where = sql.SQL(" and ").join(conds)
    async with db.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            sql.SQL("select count(*) as n from public.jobs j where {}").format(where), params
        )
        total = (await cur.fetchone())["n"]
        await cur.execute(
            sql.SQL(
                "select {} from public.jobs j {} where {} "
                "order by j.created_at desc, j.id limit %s offset %s"
            ).format(_SUMMARY, _LATEST_SCORE, where),
            [*params, limit, offset],
        )
        items = [JobSummary(**r) for r in await cur.fetchall()]
    return JobPage(items=items, total=total)


class BulkDelete(BaseModel):
    model_config = ConfigDict(extra="forbid")
    job_ids: Annotated[list[UUID], Field(min_length=1, max_length=200)]


class BulkDeleted(BaseModel):
    deleted: int


@router.post("/delete")
async def delete_jobs(body: BulkDelete, user: CurrentUser, db: UserDB) -> BulkDeleted:
    """Seçilen ilanları siler (RLS: yalnızca kullanıcının kendi ilanları)."""
    cur = await db.execute(
        "delete from public.jobs where id = any(%s) returning id", (list(set(body.job_ids)),)
    )
    deleted = [r[0] for r in await cur.fetchall()]
    for job_id in deleted:
        await audit(db, user, "job.delete", job_id)
    return BulkDeleted(deleted=len(deleted))


@router.get("/{job_id}")
async def get_job(job_id: UUID, db: UserDB) -> JobOut:
    job = await _get_job(db, job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Bulunamadı")
    return job


@router.delete("/{job_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_job(job_id: UUID, user: CurrentUser, db: UserDB) -> Response:
    cur = await db.execute("delete from public.jobs where id = %s", (job_id,))
    if cur.rowcount == 0:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Bulunamadı")
    await audit(db, user, "job.delete", job_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@on_complete("parse_job")
async def _apply_parse_job(
    db: psycopg.AsyncConnection,
    user: dict,
    task_id: UUID,
    input_: dict,
    output: dict[str, Any],
) -> None:
    refs: dict[str, str] = input_.get("refs", {})
    items = {item["job_ref"]: item for item in output["items"]}
    if set(items) != set(refs):
        raise LLMOutputError(
            [f"İlan referansları uyuşmuyor: beklenen {sorted(refs)}, gelen {sorted(items)}"]
        )
    for ref, item in items.items():
        await db.execute(
            "update public.jobs set title = %s, company = %s, location = %s, "
            "remote_type = %s, seniority = %s, required_skills = %s, preferred_skills = %s, "
            "min_experience_years = %s, language = %s, apply_email = %s, parsed_at = now() "
            "where id = %s",
            (
                item["title"],
                item["company"],
                item["location"],
                item["remote_type"],
                item["seniority"],
                item["required_skills"],
                item["preferred_skills"],
                item["min_experience_years"],
                item["language"],
                item["apply_email"],
                refs[ref],
            ),
        )
        # Yapısal parmak izi: aynı ilan farklı metinle tekrar eklenirse yakalanır.
        # Çakışırsa (zaten var) metin parmak izi kalır; ikisi kullanıcıya ayrı görünür.
        fp = structured_fingerprint(item["company"], item["title"], item["location"])
        if fp:
            try:
                async with db.transaction():
                    await db.execute(
                        "update public.jobs set fingerprint = %s where id = %s", (fp, refs[ref])
                    )
            except psycopg.errors.UniqueViolation:
                pass
