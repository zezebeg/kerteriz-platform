"""LLM görevleri API'si (`llm_tasks` tablosu).

Akış (manuel sağlayıcı):
  1. Bir özellik `create_task()` ile görev açar → durum `awaiting_response`, istem kaydedilir.
  2. Arayüz istemi gösterir; kullanıcı istediği sohbet aracına yapıştırır.
  3. Kullanıcı cevabı `POST /llm-tasks/{id}/response` ile getirir. Cevap şemaya uymazsa
     422 + sorun listesi döner (görev açık kalır, tekrar denenebilir); uyarsa `completed`.
  Parça parça ilerleyen görevler (`on_progress`, ör. çok ilanlı puanlama): cevabın geçerli
  kısmı kaydedilir; eksik kalan için görev aynı kayıtta yeni bir istemle açık kalır.
Görev çıktısı TASLAKTIR: kullanıcı onaylamadan profile ya da başka tabloya yazılmaz.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

import psycopg
from fastapi import APIRouter, HTTPException, Query, status
from fastapi.responses import JSONResponse
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from kerteriz.auth import CurrentUser
from kerteriz.config import get_api_settings
from kerteriz.deps import UserDB
from kerteriz.llm import AwaitingUser, LLMOutputError, LLMProvider, get_provider
from kerteriz.profile import audit

router = APIRouter(prefix="/llm-tasks", tags=["llm"])

MAX_RESPONSE_CHARS = 200_000
TaskStatus = Literal["pending", "awaiting_response", "completed", "failed", "cancelled"]


# Görev tamamlanınca çalışan uygulayıcılar: (db, user, task_id, input, output) → None.
# Uygulayıcı çıktıyı iş kuralına göre reddedecekse LLMOutputError fırlatır; o zaman
# yaptığı yazımlar geri alınır ve görev açık kalır.
CompletionHandler = Callable[[psycopg.AsyncConnection, dict, UUID, dict, dict], Awaitable[None]]
_ON_COMPLETE: dict[str, CompletionHandler] = {}


def on_complete(task: str) -> Callable[[CompletionHandler], CompletionHandler]:
    def register(fn: CompletionHandler) -> CompletionHandler:
        _ON_COMPLETE[task] = fn
        return fn

    return register


@dataclass(frozen=True)
class Progress:
    """Parça parça görevin bir cevaptan sonraki durumu."""

    input: dict[str, Any]  # güncellenmiş görev girdisi (ör. tamamlanan referanslar)
    output: dict[str, Any]  # şimdiye kadar kabul edilen çıktı (birikimli)
    variables: dict[str, str] | None  # kalan iş için istem değişkenleri; None = bitti
    notes: list[str]  # cevaptan alınamayan kısımlar (kullanıcıya gösterilir)


# (db, user, task_id, input, önceki çıktı, ham cevap) → Progress. Cevaptan hiçbir şey
# kabul edilemiyorsa LLMOutputError fırlatır (görev olduğu gibi açık kalır).
ProgressHandler = Callable[
    [psycopg.AsyncConnection, dict, UUID, dict, dict | None, str], Awaitable[Progress]
]
_ON_PROGRESS: dict[str, ProgressHandler] = {}


def on_progress(task: str) -> Callable[[ProgressHandler], ProgressHandler]:
    def register(fn: ProgressHandler) -> ProgressHandler:
        _ON_PROGRESS[task] = fn
        return fn

    return register


class TaskProgress(BaseModel):
    done: int
    total: int


class TaskOut(BaseModel):
    id: UUID
    task: str
    provider: str
    status: TaskStatus
    prompt: str | None
    output: dict[str, Any] | None
    error: str | None
    attempts: int
    created_at: datetime
    completed_at: datetime | None
    progress: TaskProgress | None = None


def _task_out(row: dict) -> TaskOut:
    input_ = row.get("input") or {}
    progress = None
    if row["task"] in _ON_PROGRESS and isinstance(input_.get("refs"), dict):
        progress = TaskProgress(done=len(input_.get("done", [])), total=len(input_["refs"]))
    return TaskOut(**{k: v for k, v in row.items() if k != "input"}, progress=progress)


class ResponseIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    raw: Annotated[str, Field(min_length=1, max_length=MAX_RESPONSE_CHARS)]


_COLUMNS = sql.SQL(
    "id, task::text, provider::text, status::text, prompt, output, error, attempts, "
    "created_at, completed_at, input"
)


async def _get(db: psycopg.AsyncConnection, task_id: UUID, lock: bool = False) -> dict | None:
    async with db.cursor(row_factory=dict_row) as cur:
        query = sql.SQL("select {} from public.llm_tasks where id = %s{}").format(
            _COLUMNS, sql.SQL(" for update" if lock else "")
        )
        await cur.execute(query, (task_id,))
        return await cur.fetchone()


async def create_task(
    db: psycopg.AsyncConnection,
    user: dict,
    task: str,
    variables: dict[str, str],
    input_: dict[str, Any],
    job_ids: list[UUID] | None = None,
) -> TaskOut:
    provider = get_provider(get_api_settings().llm_provider)
    outcome = await provider.run(task, variables)
    if isinstance(outcome, AwaitingUser):
        values = (outcome.prompt, None, "awaiting_response", None)
    else:
        values = (None, Jsonb(outcome.output), "completed", outcome.raw)
    async with db.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            sql.SQL(
                "insert into public.llm_tasks (user_id, task, provider, input, prompt, output, "
                "status, response_raw, completed_at, job_ids) values (%s, %s, %s, %s, %s, %s, "
                "%s, %s, case when %s then now() end, %s) returning {}"
            ).format(_COLUMNS),
            (
                user["sub"],
                task,
                provider.name,
                Jsonb(input_),
                *values,
                values[2] == "completed",
                job_ids or [],
            ),
        )
        row = await cur.fetchone()
    await audit(db, user, "llm_task.create", row["id"])
    return _task_out(row)


@router.get("")
async def list_tasks(
    db: UserDB,
    job_id: UUID | None = None,
    status_: Annotated[TaskStatus | None, Query(alias="status")] = None,
) -> list[TaskOut]:
    """Kullanıcının görevleri, yeniden eskiye. Arayüz bir ilanın açık (cevap bekleyen)
    görevlerini sayfa yenilenince de göstermek için kullanır."""
    conds, params = [sql.SQL("true")], []
    if job_id is not None:
        conds.append(sql.SQL("%s = any(job_ids)"))
        params.append(job_id)
    if status_ is not None:
        conds.append(sql.SQL("status = %s::public.llm_task_status"))
        params.append(status_)
    async with db.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            sql.SQL(
                "select {} from public.llm_tasks where {} order by created_at desc limit 50"
            ).format(_COLUMNS, sql.SQL(" and ").join(conds)),
            params,
        )
        return [_task_out(r) for r in await cur.fetchall()]


@router.get("/{task_id}")
async def get_task(task_id: UUID, db: UserDB) -> TaskOut:
    row = await _get(db, task_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Bulunamadı")
    return _task_out(row)


@router.post("/{task_id}/response", responses={422: {"description": "Cevap şemaya uymuyor"}})
async def submit_response(
    task_id: UUID, body: ResponseIn, user: CurrentUser, db: UserDB
) -> TaskOut:
    row = await _get(db, task_id, lock=True)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Bulunamadı")
    if row["status"] not in ("pending", "awaiting_response"):
        raise HTTPException(status.HTTP_409_CONFLICT, f"Görev zaten '{row['status']}' durumunda")

    provider = get_provider(row["provider"])
    if row["task"] in _ON_PROGRESS:
        return await _submit_progressive(db, user, row, body.raw, provider)
    try:
        output = provider.accept_response(row["task"], body.raw)
        handler = _ON_COMPLETE.get(row["task"])
        if handler:
            async with db.transaction():  # savepoint: reddedilirse yazımları geri al
                await handler(db, user, task_id, row["input"] or {}, output)
    except LLMOutputError as exc:
        # Hata kaydı commit edilsin diye istisna fırlatılmaz; 422 doğrudan döner.
        await db.execute(
            "update public.llm_tasks set response_raw = %s, error = %s, attempts = attempts + 1, "
            "status = 'awaiting_response' where id = %s",
            (body.raw, str(exc)[:2000], task_id),
        )
        return JSONResponse(  # type: ignore[return-value]
            status_code=422,
            content={"detail": "Cevap beklenen biçimde değil", "problems": exc.problems},
        )

    await db.execute(
        "update public.llm_tasks set response_raw = %s, output = %s, error = null, "
        "attempts = attempts + 1, status = 'completed', completed_at = now() where id = %s",
        (body.raw, Jsonb(output), task_id),
    )
    await audit(db, user, "llm_task.complete", task_id)
    return await get_task(task_id, db)


def _rejected(problems: list[str]) -> JSONResponse:
    return JSONResponse(
        status_code=422, content={"detail": "Cevap beklenen biçimde değil", "problems": problems}
    )


async def _submit_progressive(
    db: psycopg.AsyncConnection, user: dict, row: dict, raw: str, provider: LLMProvider
) -> TaskOut:
    task_id, handler = row["id"], _ON_PROGRESS[row["task"]]
    input_, output = row["input"] or {}, row["output"]
    prompt: str | None = None
    try:
        async with db.transaction():  # savepoint: reddedilirse yazımları geri al
            p = await handler(db, user, task_id, input_, output, raw)
            # Otomatik sağlayıcı (ileride) kalan işi hemen cevaplayabilir; sınırlı tekrar.
            for _ in range(5):
                if p.variables is None:
                    break
                outcome = await provider.run(row["task"], p.variables)
                if isinstance(outcome, AwaitingUser):
                    prompt = outcome.prompt
                    break
                p = await handler(db, user, task_id, p.input, p.output, outcome.raw)
    except LLMOutputError as exc:
        await db.execute(
            "update public.llm_tasks set response_raw = %s, error = %s, attempts = attempts + 1 "
            "where id = %s",
            (raw, str(exc)[:2000], task_id),
        )
        return _rejected(exc.problems)  # type: ignore[return-value]

    note = "; ".join(p.notes)[:2000] or None
    if p.variables is None:
        await db.execute(
            "update public.llm_tasks set response_raw = %s, input = %s, output = %s, "
            "error = %s, attempts = attempts + 1, status = 'completed', completed_at = now() "
            "where id = %s",
            (raw, Jsonb(p.input), Jsonb(p.output), note, task_id),
        )
        await audit(db, user, "llm_task.complete", task_id)
    else:
        await db.execute(
            "update public.llm_tasks set response_raw = %s, input = %s, output = %s, "
            "prompt = %s, error = %s, attempts = attempts + 1, status = 'awaiting_response' "
            "where id = %s",
            (raw, Jsonb(p.input), Jsonb(p.output), prompt, note, task_id),
        )
        await audit(db, user, "llm_task.progress", task_id)
    return await get_task(task_id, db)
