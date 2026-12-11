"""ATS kaynakları: Greenhouse, Lever, Ashby, SmartRecruiters.

Üçü de şirketlerin herkese açık iş ilanı panolarını anahtarsız JSON olarak sunar. Kullanıcı
takip ettiği şirketlerin kısa adlarını (`company_slugs`) kaynak ayarlarına yazar; her şirketin
tüm ilanları çekilir, unvanı hedef rollerle eşleşenler kart olur.
"""

from __future__ import annotations

import asyncio
from dataclasses import replace
from typing import Any, ClassVar

import httpx

from kerteriz.sources.base import (
    MAX_CARDS_PER_SOURCE,
    MAX_RAW_CHARS,
    SLUG_RE,
    FetchResult,
    JobCard,
    SourceError,
    clip,
    get_json,
    html_to_text,
    parse_time,
    remote_type_of,
    title_matches,
)


class _AtsAdapter:
    source_id: ClassVar[str]

    async def _company(self, client: httpx.AsyncClient, slug: str) -> list[JobCard]:
        raise NotImplementedError

    async def fetch(
        self, client: httpx.AsyncClient, queries: list[str], config: dict[str, Any]
    ) -> FetchResult:
        slugs = [s for s in config.get("company_slugs", []) if SLUG_RE.match(s)]
        if not slugs:
            return FetchResult([], ["şirket listesi boş"])
        results = await asyncio.gather(
            *(self._company(client, s) for s in slugs), return_exceptions=True
        )
        cards: list[JobCard] = []
        errors: list[str] = []
        for slug, res in zip(slugs, results, strict=True):
            if isinstance(res, SourceError):
                errors.append(f"{slug}: {res}")
            elif isinstance(res, BaseException):
                errors.append(f"{slug}: beklenmeyen cevap ({type(res).__name__})")
            else:
                cards.extend(c for c in res if title_matches(c.title, queries))
        return FetchResult(cards[:MAX_CARDS_PER_SOURCE], errors)


class GreenhouseAdapter(_AtsAdapter):
    source_id = "greenhouse"

    async def _company(self, client: httpx.AsyncClient, slug: str) -> list[JobCard]:
        data = await get_json(
            client,
            "GET",
            f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs",
            params={"content": "true"},
        )
        cards = []
        for j in data.get("jobs", []):
            title = clip(j.get("title"))
            if not title or j.get("id") is None:
                continue
            location = clip((j.get("location") or {}).get("name"))
            cards.append(
                JobCard(
                    source_id=self.source_id,
                    external_id=f"{slug}:{j['id']}",
                    url=clip(j.get("absolute_url"), 2000),
                    title=title,
                    company=clip(j.get("company_name")) or slug,
                    location=location,
                    remote_type=remote_type_of(location),
                    raw_text=html_to_text(j.get("content")),
                    posted_at=parse_time(j.get("first_published") or j.get("updated_at")),
                )
            )
        return cards


class LeverAdapter(_AtsAdapter):
    source_id = "lever"

    async def _company(self, client: httpx.AsyncClient, slug: str) -> list[JobCard]:
        data = await get_json(
            client, "GET", f"https://api.lever.co/v0/postings/{slug}", params={"mode": "json"}
        )
        if not isinstance(data, list):
            raise SourceError("beklenmeyen cevap")
        cards = []
        for j in data:
            title = clip(j.get("text"))
            if not title or not j.get("id"):
                continue
            cats = j.get("categories") or {}
            location = clip(cats.get("location"))
            parts = [j.get("descriptionPlain") or html_to_text(j.get("description"))]
            for section in j.get("lists") or []:
                parts.append(clip(section.get("text")))
                parts.append(html_to_text(section.get("content")))
            parts.append(j.get("additionalPlain"))
            raw = "\n".join(p for p in parts if p)
            cards.append(
                JobCard(
                    source_id=self.source_id,
                    external_id=f"{slug}:{j['id']}",
                    url=clip(j.get("hostedUrl"), 2000),
                    title=title,
                    company=slug,
                    location=location,
                    remote_type=remote_type_of(j.get("workplaceType") or location),
                    raw_text=raw[:MAX_RAW_CHARS] or None,
                    posted_at=parse_time(j.get("createdAt")),
                )
            )
        return cards


class AshbyAdapter(_AtsAdapter):
    source_id = "ashby"

    async def _company(self, client: httpx.AsyncClient, slug: str) -> list[JobCard]:
        data = await get_json(
            client,
            "GET",
            f"https://api.ashbyhq.com/posting-api/job-board/{slug}",
            params={"includeCompensation": "false"},
        )
        cards = []
        for j in data.get("jobs", []):
            title = clip(j.get("title"))
            if not title or not j.get("id") or j.get("isListed") is False:
                continue
            location = clip(j.get("location"))
            remote = remote_type_of(j.get("workplaceType"))
            if remote == "unknown" and j.get("isRemote"):
                remote = "remote"
            cards.append(
                JobCard(
                    source_id=self.source_id,
                    external_id=f"{slug}:{j['id']}",
                    url=clip(j.get("jobUrl"), 2000),
                    title=title,
                    company=slug,
                    location=location,
                    remote_type=remote,
                    raw_text=(
                        j.get("descriptionPlain") or html_to_text(j.get("descriptionHtml")) or ""
                    )[:MAX_RAW_CHARS]
                    or None,
                    posted_at=parse_time(j.get("publishedAt")),
                )
            )
        return cards


SR_API = "https://api.smartrecruiters.com/v1/companies"


class SmartRecruitersAdapter(_AtsAdapter):
    """Yalnızca Türkiye ilanları (`country=tr`); unvanı eşleşenlerin tam metni ayrıca çekilir."""

    source_id = "smartrecruiters"
    MAX_DETAILS = 20  # şirket başına

    async def _company(self, client: httpx.AsyncClient, slug: str) -> list[JobCard]:
        base = f"{SR_API}/{slug}/postings"
        data = await get_json(client, "GET", base, params={"country": "tr", "limit": 100})
        cards = []
        for j in data.get("content", []):
            title = clip(j.get("name"))
            if not title or not j.get("id"):
                continue
            loc = j.get("location") or {}
            location = clip(", ".join(x for x in (loc.get("city"), loc.get("country")) if x))
            cards.append(
                JobCard(
                    source_id=self.source_id,
                    external_id=f"{slug}:{j['id']}",
                    url=f"https://jobs.smartrecruiters.com/{slug}/{j['id']}",
                    title=title,
                    company=clip((j.get("company") or {}).get("name")) or slug,
                    location=location,
                    remote_type="remote" if loc.get("remote") else "unknown",
                    raw_text=None,
                    posted_at=parse_time(j.get("releasedDate")),
                )
            )
        return cards

    async def fetch(
        self, client: httpx.AsyncClient, queries: list[str], config: dict[str, Any]
    ) -> FetchResult:
        result = await super().fetch(client, queries, config)
        # Eşleşen ilanların tam metni (puanlama için); şirket başına sınırlı.
        per_company: dict[str, int] = {}
        detailed = []
        for c in result.cards:
            slug, pid = c.external_id.split(":", 1)
            if per_company.get(slug, 0) < self.MAX_DETAILS:
                per_company[slug] = per_company.get(slug, 0) + 1
                try:
                    d = await get_json(client, "GET", f"{SR_API}/{slug}/postings/{pid}")
                    sections = ((d.get("jobAd") or {}).get("sections") or {}).values()
                    text = "\n\n".join(
                        t for s in sections if (t := html_to_text((s or {}).get("text")))
                    )
                    if text:
                        c = replace(c, raw_text=text[:MAX_RAW_CHARS])
                    if d.get("postingUrl"):
                        c = replace(c, url=clip(d["postingUrl"], 2000))
                except SourceError as exc:
                    result.errors.append(f"{slug}: ayrıntı alınamadı ({exc})")
            if not c.raw_text:
                summary = "\n".join(x for x in (c.title, c.company, c.location) if x)
                c = replace(c, raw_text=summary)
            detailed.append(c)
        return FetchResult(detailed, result.errors)
