"""Arama sorguları (Sürüm 2, sorgu genişletme).

Kullanıcı tarama için kullanılacak sorguları kendisi ekler/kapatır/siler; "Yapay zekâ ile öner"
`expand_queries` görevi açar, cevap gelince öneriler `generated = true` olarak listeye eklenir
(zaten varsa dokunulmaz, kullanıcının kapattığı yeniden açılmaz). Tarama açık sorguları
kullanır; liste boşsa profildeki hedef rollere düşer (bkz. `scans.py`).
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

import psycopg
from fastapi import APIRouter, HTTPException, Response, status
from psycopg.rows import dict_row
from pydantic import BaseModel, ConfigDict, Field, field_validator

from kerteriz.auth import CurrentUser
from kerteriz.deps import UserDB
from kerteriz.llm.contracts import jobs_block
from kerteriz.llm_tasks import TaskOut, create_task, on_complete
from kerteriz.profile import audit
from kerteriz.scoring import build_profile_block

router = APIRouter(prefix="/search-queries", tags=["search-queries"])

MAX_QUERIES = 100  # kullanıcı başına
MAX_SUGGESTIONS = 25
MAX_LANDMARKS = 5

_COLUMNS = "id, query, language::text, generated, enabled, created_at"


class QueryIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: Annotated[str, Field(min_length=2, max_length=80)]
    language: Literal["tr", "en"] = "tr"

    @field_validator("query")
    @classmethod
    def _clean(cls, v: str) -> str:
        v = " ".join(v.split())
        if len(v) < 2:
            raise ValueError("Sorgu en az 2 karakter olmalı")
        return v


class QueryPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool


class QueryOut(BaseModel):
    id: UUID
    query: str
    language: str
    generated: bool
    enabled: bool
    created_at: datetime


async def _get(db: psycopg.AsyncConnection, query_id: UUID) -> QueryOut:
    async with db.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            f"select {_COLUMNS} from public.search_queries where id = %s",  # noqa: S608
            (query_id,),
        )
        row = await cur.fetchone()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Bulunamadı")
    return QueryOut(**row)


async def enabled_queries(db: psycopg.AsyncConnection) -> list[str]:
    """Taramada kullanılacak açık sorgular (aynı metin iki dilde varsa bir kez)."""
    cur = await db.execute(
        "select query from public.search_queries where enabled order by created_at, id"
    )
    out: list[str] = []
    for (q,) in await cur.fetchall():
        if q.casefold() not in {x.casefold() for x in out}:
            out.append(q)
    return out


@router.get("")
async def list_queries(db: UserDB) -> list[QueryOut]:
    async with db.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            f"select {_COLUMNS} from public.search_queries "  # noqa: S608
            "order by generated, created_at, id"
        )
        return [QueryOut(**r) for r in await cur.fetchall()]


@router.post("", status_code=status.HTTP_201_CREATED)
async def add_query(body: QueryIn, user: CurrentUser, db: UserDB) -> QueryOut:
    cur = await db.execute("select count(*) from public.search_queries")
    if (await cur.fetchone())[0] >= MAX_QUERIES:
        raise HTTPException(422, f"En fazla {MAX_QUERIES} sorgu eklenebilir")
    cur = await db.execute(
        "insert into public.search_queries (user_id, query, language) values (%s, %s, %s) "
        "on conflict (user_id, query, language) do nothing returning id",
        (user["sub"], body.query, body.language),
    )
    row = await cur.fetchone()
    if row is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Bu sorgu zaten listede")
    await audit(db, user, "search_query.create", row[0])
    return await _get(db, row[0])


@router.patch("/{query_id}")
async def update_query(query_id: UUID, body: QueryPatch, user: CurrentUser, db: UserDB) -> QueryOut:
    cur = await db.execute(
        "update public.search_queries set enabled = %s where id = %s", (body.enabled, query_id)
    )
    if cur.rowcount == 0:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Bulunamadı")
    await audit(db, user, "search_query.update", query_id)
    return await _get(db, query_id)


@router.delete("/{query_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_query(query_id: UUID, user: CurrentUser, db: UserDB) -> Response:
    cur = await db.execute("delete from public.search_queries where id = %s", (query_id,))
    if cur.rowcount == 0:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Bulunamadı")
    await audit(db, user, "search_query.delete", query_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/suggest", status_code=status.HTTP_201_CREATED)
async def suggest_queries(user: CurrentUser, db: UserDB) -> TaskOut:
    """Profil (ve varsa landmark ilanlar) → `expand_queries` görevi. Yalnızca butonla."""
    profile_block = await build_profile_block(db)  # profil boşsa 422
    cur = await db.execute(
        "select j.raw_text from public.landmarks l join public.jobs j on j.id = l.job_id "
        "where j.raw_text is not null order by l.created_at desc limit %s",
        (MAX_LANDMARKS,),
    )
    landmarks = [r[0] for r in await cur.fetchall()]
    block = jobs_block([(f"J{i}", t) for i, t in enumerate(landmarks, 1)]) or "(yok)"
    return await create_task(
        db,
        user,
        "expand_queries",
        {
            "profile_block": profile_block,
            "jobs_block": block,
            "max_queries": str(MAX_SUGGESTIONS),
        },
        {},
    )


@on_complete("expand_queries")
async def _apply_expand_queries(
    db: psycopg.AsyncConnection,
    user: dict,
    task_id: UUID,
    input_: dict,
    output: dict[str, Any],
) -> None:
    for item in output["queries"][:MAX_SUGGESTIONS]:
        query = " ".join(str(item["query"]).split())
        if len(query) < 2:
            continue
        await db.execute(
            "insert into public.search_queries (user_id, query, language, generated) "
            "values (%s, %s, %s, true) on conflict (user_id, query, language) do nothing",
            (user["sub"], query, item["language"]),
        )
