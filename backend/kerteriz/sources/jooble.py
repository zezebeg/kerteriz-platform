"""Jooble: anahtar kelime + konumla iş ilanı arama API'si (ücretsiz anahtar gerekir).

Anahtar sunucu `.env`'inde `JOOBLE_API_KEY`; istemciye hiç gitmez. Jooble yalnızca kısa bir
özet (snippet) verir; tam metin ilanın kendi sayfasındadır. Kartta özet saklanır.
"""

from __future__ import annotations

import asyncio
from typing import Any, ClassVar

import httpx

from kerteriz.sources.base import (
    MAX_CARDS_PER_SOURCE,
    FetchResult,
    JobCard,
    SourceError,
    clip,
    get_json,
    html_to_text,
    parse_time,
    remote_type_of,
)

MAX_QUERIES = 15  # tarama başına; sorgu başına tek istek


class JoobleAdapter:
    source_id: ClassVar[str] = "jooble"

    def __init__(self, api_key: str) -> None:
        self._key = api_key

    async def _query(
        self, client: httpx.AsyncClient, keywords: str, location: str
    ) -> list[JobCard]:
        data = await get_json(
            client,
            "POST",
            f"https://jooble.org/api/{self._key}",
            json={"keywords": keywords, "location": location, "page": "1"},
        )
        cards = []
        for j in data.get("jobs", []):
            title = clip(html_to_text(j.get("title")))
            if not title or j.get("id") is None:
                continue
            snippet = html_to_text(j.get("snippet"))
            loc = clip(j.get("location"))
            cards.append(
                JobCard(
                    source_id=self.source_id,
                    external_id=str(j["id"]),
                    url=clip(j.get("link"), 2000),
                    title=title,
                    company=clip(j.get("company")) or "",
                    location=loc,
                    remote_type=remote_type_of(f"{j.get('type', '')} {loc or ''}"),
                    raw_text=snippet,
                    posted_at=parse_time(j.get("updated")),
                )
            )
        return cards

    async def fetch(
        self, client: httpx.AsyncClient, queries: list[str], config: dict[str, Any]
    ) -> FetchResult:
        if not queries:
            return FetchResult([], ["arama sorgusu yok (profilde hedef rol ekle)"])
        location = str(config.get("location") or "")
        qs = queries[:MAX_QUERIES]
        results = await asyncio.gather(
            *(self._query(client, q, location) for q in qs), return_exceptions=True
        )
        cards: dict[str, JobCard] = {}
        errors: list[str] = []
        for q, res in zip(qs, results, strict=True):
            if isinstance(res, SourceError):
                # Hata metninde anahtarı taşıyan adres yok; yalnızca sorgu adı yazılır.
                errors.append(f"'{q}': {res}")
            elif isinstance(res, BaseException):
                errors.append(f"'{q}': beklenmeyen cevap ({type(res).__name__})")
            else:
                for c in res:
                    cards.setdefault(c.external_id, c)
        return FetchResult(list(cards.values())[:MAX_CARDS_PER_SOURCE], errors)
