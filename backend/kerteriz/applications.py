"""Başvuru takibi ve hatırlatıcılar (Sürüm 1).

Durum değişikliğinin yan etkilerini veritabanı tetikleyicileri yapar (migration):
  * `status_changed_at`, `applied_at` (ilk ilerlemede),
  * `application_status_history` satırı,
  * bekleyen hatırlatıcıları kapatıp yeni durum için (applied / interview) yenisini kurmak;
    süre `user_settings.reminder_days_*`.
Bu modül yalnızca API'dir; kural tek yerde (veritabanında) kalır.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

import psycopg
from fastapi import APIRouter, HTTPException, Query, Response, status
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from kerteriz.auth import CurrentUser
from kerteriz.deps import UserDB
from kerteriz.profile import audit

router = APIRouter(tags=["applications"])

AppStatus = Literal[
    "saved", "applied", "interview", "offer", "rejected", "no_response", "withdrawn"
]
Notes = Annotated[str, Field(max_length=5000)]
Email = Annotated[str, Field(max_length=200)]
NOT_FOUND = HTTPException(status.HTTP_404_NOT_FOUND, "Bulunamadı")


class ApplicationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    job_id: UUID
    status: AppStatus = "saved"
    notes: Notes | None = None
    contact_email: Email | None = None


class ApplicationPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: AppStatus | None = None
    notes: Notes | None = None
    contact_email: Email | None = None


class ApplicationSummary(BaseModel):
    id: UUID
    job_id: UUID
    status: AppStatus
    title: str | None
    company: str | None
    applied_at: datetime | None
    status_changed_at: datetime
    next_reminder_at: datetime | None


class HistoryEntry(BaseModel):
    from_status: AppStatus | None
    to_status: AppStatus
    changed_at: datetime


class ApplicationOut(ApplicationSummary):
    notes: str | None
    contact_email: str | None
    job_snapshot: dict[str, Any] | None
    history: list[HistoryEntry]


class ReminderOut(BaseModel):
    id: UUID
    application_id: UUID
    due_at: datetime
    reason: AppStatus
    status: Literal["pending", "done", "dismissed"]
    title: str | None
    company: str | None


class ReminderPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["done", "dismissed"]


_SUMMARY = """
select a.id, a.job_id, a.status::text, a.job_snapshot->>'title' as title,
       a.job_snapshot->>'company' as company, a.applied_at, a.status_changed_at,
       (select min(r.due_at) from public.reminders r
         where r.application_id = a.id and r.status = 'pending') as next_reminder_at
"""


async def _rows(db: psycopg.AsyncConnection, query: str, params=()) -> list[dict]:
    async with db.cursor(row_factory=dict_row) as cur:
        await cur.execute(query, params)
        return await cur.fetchall()


async def _get_app(db: psycopg.AsyncConnection, app_id: UUID) -> ApplicationOut:
    rows = await _rows(
        db,
        _SUMMARY + ", a.notes, a.contact_email, a.job_snapshot "
        "from public.applications a where a.id = %s",
        (app_id,),
    )
    if not rows:
        raise NOT_FOUND
    history = await _rows(
        db,
        "select from_status::text, to_status::text, changed_at "
        "from public.application_status_history where application_id = %s order by changed_at, id",
        (app_id,),
    )
    return ApplicationOut(**rows[0], history=[HistoryEntry(**h) for h in history])


@router.post("/applications", status_code=status.HTTP_201_CREATED)
async def create_application(body: ApplicationIn, user: CurrentUser, db: UserDB) -> ApplicationOut:
    # İlan yayından kalkabilir: başvuru anındaki kopyası saklanır.
    jobs = await _rows(
        db,
        "select title, company, location, raw_text, "
        "(select array_agg(s.url) from public.job_sightings s "
        " where s.job_id = j.id and s.url is not null) as urls "
        "from public.jobs j where j.id = %s",
        (body.job_id,),
    )
    if not jobs:
        raise NOT_FOUND
    try:
        async with db.transaction():
            cur = await db.execute(
                "insert into public.applications "
                "(user_id, job_id, status, notes, contact_email, job_snapshot) "
                "values (%s, %s, %s, %s, %s, %s) returning id",
                (
                    user["sub"],
                    body.job_id,
                    body.status,
                    body.notes,
                    body.contact_email,
                    Jsonb(jobs[0]),
                ),
            )
    except psycopg.errors.UniqueViolation as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, "Bu ilan için başvuru zaten var") from exc
    app_id = (await cur.fetchone())[0]
    await audit(db, user, "application.create", app_id)
    return await _get_app(db, app_id)


@router.get("/applications")
async def list_applications(
    db: UserDB, status_: Annotated[AppStatus | None, Query(alias="status")] = None
) -> list[ApplicationSummary]:
    where = " where a.status = %s" if status_ else ""
    rows = await _rows(
        db,
        _SUMMARY + " from public.applications a" + where + " order by a.status_changed_at desc",
        (status_,) if status_ else (),
    )
    return [ApplicationSummary(**r) for r in rows]


@router.get("/applications/{app_id}")
async def get_application(app_id: UUID, db: UserDB) -> ApplicationOut:
    return await _get_app(db, app_id)


@router.patch("/applications/{app_id}")
async def update_application(
    app_id: UUID, body: ApplicationPatch, user: CurrentUser, db: UserDB
) -> ApplicationOut:
    values = body.model_dump(exclude_unset=True)
    if "status" in values and values["status"] is None:
        raise HTTPException(422, "status boş (null) olamaz")
    if values:
        sets = ", ".join(f"{k} = %({k})s" for k in values)  # anahtarlar modelden, sabit
        cur = await db.execute(
            f"update public.applications set {sets} where id = %(_id)s",  # noqa: S608
            {**values, "_id": app_id},
        )
        if cur.rowcount == 0:
            raise NOT_FOUND
        await audit(db, user, "application.update", app_id)
    return await _get_app(db, app_id)


@router.delete("/applications/{app_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_application(app_id: UUID, user: CurrentUser, db: UserDB) -> Response:
    cur = await db.execute("delete from public.applications where id = %s", (app_id,))
    if cur.rowcount == 0:
        raise NOT_FOUND
    await audit(db, user, "application.delete", app_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/reminders")
async def list_reminders(
    db: UserDB, due_only: Annotated[bool, Query(alias="due")] = False
) -> list[ReminderOut]:
    """Bekleyen hatırlatıcılar; `?due=true` yalnızca zamanı gelmiş olanlar (sessiz kalanlar)."""
    rows = await _rows(
        db,
        "select r.id, r.application_id, r.due_at, r.reason::text, r.status::text, "
        "a.job_snapshot->>'title' as title, a.job_snapshot->>'company' as company "
        "from public.reminders r join public.applications a on a.id = r.application_id "
        "where r.status = 'pending'" + (" and r.due_at <= now()" if due_only else "") + " "
        "order by r.due_at",
    )
    return [ReminderOut(**r) for r in rows]


@router.patch("/reminders/{reminder_id}")
async def resolve_reminder(
    reminder_id: UUID, body: ReminderPatch, user: CurrentUser, db: UserDB
) -> Response:
    cur = await db.execute(
        "update public.reminders set status = %s, resolved_at = now() "
        "where id = %s and status = 'pending'",
        (body.status, reminder_id),
    )
    if cur.rowcount == 0:
        raise NOT_FOUND
    await audit(db, user, f"reminder.{body.status}", reminder_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
