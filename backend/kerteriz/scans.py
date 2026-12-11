"""Kaynak ayarları ve "Şimdi tara": API kaynaklarından ilan toplama (Sürüm 2).

Akış (`POST /scans`): kullanıcının açık kaynakları ve hedef rolleri okunur → adaptörler
paralel çalışır (veritabanı işlemi AÇIK DEĞİLKEN; ağ beklerken bağlantı tutulmaz) → kartlar
tek işlemde ilanlara dönüşür. Tarama kullanıcının isteğiyle, onun RLS'li işleminde yapılır;
service_role kullanılmaz.

Tekrar ayıklama: aynı kaynaktaki aynı ilan (`external_id`) yeniden eklenmez, yalnızca
`last_seen_at` güncellenir. Farklı kaynaktan gelen aynı ilan (şirket + unvan + konum aynı)
tek kayıtta birleşir; yeni bir `job_sightings` satırı eklenir.
"""

from __future__ import annotations

import asyncio
import hashlib
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID

import httpx
import psycopg
from fastapi import APIRouter, Depends, HTTPException, status
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel, ConfigDict, Field, field_validator

from kerteriz.auth import CurrentUser
from kerteriz.config import get_api_settings
from kerteriz.db import user_transaction
from kerteriz.deps import UserDB, get_pool
from kerteriz.jobs import structured_fingerprint
from kerteriz.profile import audit
from kerteriz.queries import enabled_queries
from kerteriz.sources import (
    SCAN_SOURCES,
    FetchResult,
    JobCard,
    SourceAdapter,
    available_adapters,
)
from kerteriz.sources.base import SLUG_RE, is_senior
from kerteriz.sources.remote_boards import MIN_INTERVAL_HOURS

router = APIRouter(tags=["sources"])

ATS_SOURCES = {"greenhouse", "lever", "ashby", "smartrecruiters"}
SLUG_HELP = {
    "greenhouse": "boards.greenhouse.io/<kısa-ad>",
    "lever": "jobs.lever.co/<kısa-ad>",
    "ashby": "jobs.ashbyhq.com/<kısa-ad>",
    "smartrecruiters": "jobs.smartrecruiters.com/<kısa-ad> (yalnızca Türkiye ilanları)",
    "remotive": "Uzaktan ilanlar; Türkiye'den başvurulabilenler. Günde en fazla 4 tarama.",
    "himalayas": "Uzaktan ilanlar; Türkiye'den başvurulabilenler.",
    "jobicy": "Uzaktan ilanlar; Türkiye'den başvurulabilenler.",
    "remoteok": "Uzaktan ilanlar; Türkiye'den başvurulabilenler.",
    "arbeitnow": "Avrupa panosu; yalnızca uzaktan ilanlar.",
    "careerjet": "Türkiye'deki birçok iş sitesinin ilanlarını toplayan arama motoru.",
}
KEY_SOURCES = {"jooble": "JOOBLE_API_KEY", "careerjet": "CAREERJET_API_KEY"}


# ---------------------------------------------------------------------------
# Bağımlılıklar (testlerde sahte HTTP ve anahtar verilir)
# ---------------------------------------------------------------------------
async def get_http_client() -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(20.0, connect=10.0),
        headers={"User-Agent": "Kerteriz/0.1 (is basvuru takipcisi)"},
        follow_redirects=False,
    ) as client:
        yield client


def get_jooble_key() -> str | None:
    key = get_api_settings().jooble_api_key
    return key.get_secret_value() if key else None


HttpClient = Annotated[httpx.AsyncClient, Depends(get_http_client)]


def get_careerjet_key() -> str | None:
    key = get_api_settings().careerjet_api_key
    return key.get_secret_value() if key else None


def get_careerjet_referer() -> str | None:
    return get_api_settings().careerjet_referer


def get_source_keys(
    jooble: Annotated[str | None, Depends(get_jooble_key)],
    careerjet: Annotated[str | None, Depends(get_careerjet_key)],
    referer: Annotated[str | None, Depends(get_careerjet_referer)],
) -> dict[str, str | None]:
    return {"jooble": jooble, "careerjet": careerjet, "careerjet_referer": referer}


SourceKeys = Annotated[dict[str, str | None], Depends(get_source_keys)]
Pool = Annotated[AsyncConnectionPool, Depends(get_pool)]


# ---------------------------------------------------------------------------
# Modeller
# ---------------------------------------------------------------------------
class SourceConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    company_slugs: Annotated[list[str], Field(max_length=30)] = []
    location: Annotated[str, Field(max_length=100)] = ""

    @field_validator("company_slugs", mode="before")
    @classmethod
    def _slugs(cls, v: object) -> object:
        if not isinstance(v, list):
            return v
        out: list[str] = []
        for s in v:
            s = str(s).strip().lower()
            if not s:
                continue
            if not SLUG_RE.match(s):
                raise ValueError(f"Geçersiz kısa ad: {s!r} (yalnızca a-z, 0-9, '.', '_', '-')")
            if s not in out:
                out.append(s)
        return out


class SourceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool
    config: SourceConfig = SourceConfig()


class SourceOut(BaseModel):
    id: str
    display_name: str
    kind: Literal["ats", "search", "feed"]
    available: bool
    unavailable_reason: str | None = None
    help: str | None = None
    enabled: bool
    config: SourceConfig


class ScanRunOut(BaseModel):
    id: UUID
    source_id: str
    status: str
    queries: list[str]
    cards_collected: int
    new_jobs: int
    error: str | None
    skipped_senior: int = 0  # "Kıdemli ilanları alma" ayarıyla elenen (yalnızca tarama cevabında)
    started_at: datetime
    finished_at: datetime | None


class ScanOut(BaseModel):
    runs: list[ScanRunOut]
    new_jobs: int


# ---------------------------------------------------------------------------
# Kaynak ayarları
# ---------------------------------------------------------------------------
async def _sources(db: psycopg.AsyncConnection, keys: dict[str, str | None]) -> list[SourceOut]:
    async with db.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            "select s.id, s.display_name, coalesce(u.enabled, false) as enabled, "
            "coalesce(u.config, '{}'::jsonb) as config "
            "from public.sources s left join public.user_source_settings u "
            "on u.source_id = s.id where s.id = any(%s) and s.is_available",
            (list(SCAN_SOURCES),),
        )
        rows = {r["id"]: r for r in await cur.fetchall()}
    out = []
    for sid in SCAN_SOURCES:
        if sid not in rows:
            continue
        r = rows[sid]
        no_key = sid in KEY_SOURCES and not keys.get(sid)
        cfg = r["config"] or {}
        out.append(
            SourceOut(
                id=sid,
                display_name=r["display_name"],
                kind="ats" if sid in ATS_SOURCES else "search" if sid in KEY_SOURCES else "feed",
                available=not no_key,
                unavailable_reason=f"Sunucuda {KEY_SOURCES[sid]} tanımlı değil" if no_key else None,
                help=SLUG_HELP.get(sid),
                enabled=r["enabled"] and not no_key,
                config=SourceConfig(
                    company_slugs=cfg.get("company_slugs", []),
                    location=cfg.get("location", ""),
                ),
            )
        )
    return out


@router.get("/sources")
async def list_sources(db: UserDB, keys: SourceKeys) -> list[SourceOut]:
    return await _sources(db, keys)


@router.put("/sources/{source_id}")
async def update_source(
    source_id: str, body: SourceIn, user: CurrentUser, db: UserDB, keys: SourceKeys
) -> SourceOut:
    if source_id not in SCAN_SOURCES:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Bilinmeyen kaynak")
    await db.execute(
        "insert into public.user_source_settings (user_id, source_id, enabled, config) "
        "values (%s, %s, %s, %s) on conflict (user_id, source_id) do update "
        "set enabled = excluded.enabled, config = excluded.config, updated_at = now()",
        (user["sub"], source_id, body.enabled, Jsonb(body.config.model_dump())),
    )
    await audit(db, user, "source.update")
    return next(s for s in await _sources(db, keys) if s.id == source_id)


# ---------------------------------------------------------------------------
# Tarama
# ---------------------------------------------------------------------------
def card_fingerprint(card: JobCard) -> str:
    fp = structured_fingerprint(card.company, card.title, card.location)
    if fp:
        return fp
    digest = hashlib.sha256(f"{card.source_id}:{card.external_id}".encode()).hexdigest()[:32]
    return f"src:{digest}"


async def ingest(
    db: psycopg.AsyncConnection, user_id: str, run_id: UUID, cards: list[JobCard]
) -> int:
    """Kartları ilanlara çevirir; yeni eklenen ilan sayısını döndürür.

    RLS'e ek olarak her sorgu `user_id`'yi açıkça filtreler: ileride arka plan işçisi
    (RLS'siz bağlantı) de bu fonksiyonu kullanabilsin.
    """
    new = 0
    for c in cards:
        cur = await db.execute(
            "select job_id from public.job_sightings "
            "where user_id = %s and source_id = %s and external_id = %s",
            (user_id, c.source_id, c.external_id),
        )
        if row := await cur.fetchone():
            await db.execute(
                "update public.jobs set last_seen_at = now(), is_active_on_source = true "
                "where user_id = %s and id = %s",
                (user_id, row[0]),
            )
            continue
        fp = card_fingerprint(c)
        cur = await db.execute(
            "insert into public.jobs (user_id, fingerprint, title, company, location, "
            "remote_type, raw_text, description_snippet, posted_at) "
            "values (%s, %s, %s, %s, %s, %s::public.remote_type, %s, %s, %s) "
            "on conflict (user_id, fingerprint) do nothing returning id",
            (
                user_id,
                fp,
                c.title,
                c.company or None,
                c.location,
                c.remote_type,
                c.raw_text,
                c.snippet,
                c.posted_at,
            ),
        )
        if row := await cur.fetchone():
            job_id = row[0]
            new += 1
        else:  # başka kaynaktan zaten gelmiş: aynı kayda bağla
            cur = await db.execute(
                "update public.jobs set last_seen_at = now() "
                "where user_id = %s and fingerprint = %s returning id",
                (user_id, fp),
            )
            job_id = (await cur.fetchone())[0]
        await db.execute(
            "insert into public.job_sightings "
            "(user_id, job_id, source_id, external_id, url, scan_run_id) "
            "values (%s, %s, %s, %s, %s, %s) on conflict do nothing",
            (user_id, job_id, c.source_id, c.external_id, c.url, run_id),
        )
    return new


_RUN_COLUMNS = sql.SQL(
    "id, source_id, status::text, queries, cards_collected, new_jobs, error, "
    "started_at, finished_at"
)


@router.post("/scans", status_code=status.HTTP_201_CREATED)
async def run_scan(user: CurrentUser, pool: Pool, http: HttpClient, keys: SourceKeys) -> ScanOut:
    # 1) Ayarları oku (kısa işlem)
    async with pool.connection() as conn, user_transaction(conn, user) as db:
        sources = [s for s in await _sources(db, keys) if s.enabled]
        cur = await db.execute("select target_roles, hard_constraints from public.profiles")
        row = await cur.fetchone()
        saved_queries = await enabled_queries(db)
        cur = await db.execute(
            "select source_id, max(started_at) from public.scan_runs "
            "where status = 'completed' and source_id = any(%s) group by source_id",
            (list(MIN_INTERVAL_HOURS),),
        )
        last_ok = dict(await cur.fetchall())
    if not sources:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Açık kaynak yok. Profil → Kaynaklar bölümünden en az bir kaynağı aç.",
        )
    # Arama sorguları listesi (Profil → Arama sorguları); boşsa hedef roller
    queries = saved_queries or [q for q in (row[0] if row else []) if q.strip()]
    # Varsayılan AÇIK: ayar hiç kaydedilmemişse kıdemli unvanlar alınmaz.
    exclude_senior = bool(((row[1] if row else None) or {}).get("exclude_senior", True))
    adapters: dict[str, SourceAdapter] = available_adapters(
        keys["jooble"], keys["careerjet"], keys.get("careerjet_referer")
    )

    # 2) Kaynakları paralel çek (veritabanı bağlantısı tutulmadan)
    started = datetime.now(UTC)

    async def fetch_one(s: SourceOut) -> FetchResult:
        # Kaynağın istediği en az aralık (ör. Remotive günde en fazla 4 istek)
        hours = MIN_INTERVAL_HOURS.get(s.id)
        last = last_ok.get(s.id)
        if hours and last and started - last < timedelta(hours=hours):
            nxt = (last + timedelta(hours=hours)).astimezone().strftime("%H:%M")
            return FetchResult([], [f"bu kaynak {hours} saatte bir taranabilir; sonraki: {nxt}"])
        return await adapters[s.id].fetch(http, queries, s.config.model_dump())

    results = await asyncio.gather(*(fetch_one(s) for s in sources), return_exceptions=True)

    # 3) Kartları kaydet (tek işlem)
    runs: list[ScanRunOut] = []
    async with pool.connection() as conn, user_transaction(conn, user) as db:
        for s, res in zip(sources, results, strict=True):
            if isinstance(res, BaseException):
                cards, errors = [], [f"beklenmeyen hata ({type(res).__name__})"]
            else:
                cards, errors = res.cards, res.errors
            skipped = 0
            if exclude_senior:
                kept = [c for c in cards if not is_senior(c.title)]
                skipped, cards = len(cards) - len(kept), kept
            state = "failed" if errors and not cards else "completed"
            async with db.cursor(row_factory=dict_row) as cur:
                await cur.execute(
                    "insert into public.scan_runs (user_id, source_id, status, queries, "
                    "cards_collected, error, started_at, finished_at) "
                    "values (%s, %s, %s::public.scan_status, %s, %s, %s, %s, now()) "
                    "returning id",
                    (
                        user["sub"],
                        s.id,
                        state,
                        queries,
                        len(cards),
                        "; ".join(errors)[:2000] or None,
                        started,
                    ),
                )
                run_id = (await cur.fetchone())["id"]
                new = await ingest(db, user["sub"], run_id, cards)
                await cur.execute(
                    sql.SQL(
                        "update public.scan_runs set new_jobs = %s where id = %s returning {}"
                    ).format(_RUN_COLUMNS),
                    (new, run_id),
                )
                runs.append(ScanRunOut(**await cur.fetchone(), skipped_senior=skipped))
            await audit(db, user, "scan.run", run_id)
    return ScanOut(runs=runs, new_jobs=sum(r.new_jobs for r in runs))


@router.get("/scans")
async def list_scans(db: UserDB) -> list[ScanRunOut]:
    async with db.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            sql.SQL("select {} from public.scan_runs order by started_at desc, id limit 20").format(
                _RUN_COLUMNS
            )
        )
        return [ScanRunOut(**r) for r in await cur.fetchall()]
