"""Careerjet: Türkiye dahil 90+ ülkede birçok iş sitesinin ilanını toplayan arama motoru.

Resmi JSON API; siteye gezinti yok. Ücretsiz yayıncı anahtarı gerekir (`CAREERJET_API_KEY`,
sunucu `.env`'i). Uzaktan ilan panoları `remote_boards.py`'de.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
from datetime import UTC, datetime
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


def _gather_errors(
    qs: list[str], results: list[Any], cards: dict[str, JobCard], errors: list[str]
) -> None:
    for q, res in zip(qs, results, strict=True):
        if isinstance(res, SourceError):
            errors.append(f"'{q}': {res}")
        elif isinstance(res, BaseException):
            errors.append(f"'{q}': beklenmeyen cevap ({type(res).__name__})")
        else:
            for c in res:
                cards.setdefault(c.external_id, c)


# ---------------------------------------------------------------------------
# Careerjet
# ---------------------------------------------------------------------------
class CareerjetAdapter:
    source_id: ClassVar[str] = "careerjet"
    MAX_QUERIES = 10
    LOCALE = "tr_TR"

    def __init__(self, api_key: str, referer: str | None = None) -> None:
        token = base64.b64encode(f"{api_key}:".encode()).decode()
        self._auth = {"Authorization": f"Basic {token}"}
        if referer:  # yayıncı kaydındaki site adresi; yoksa API 403 döner
            self._auth["Referer"] = referer

    async def _query(self, client: httpx.AsyncClient, q: str, location: str) -> list[JobCard]:
        params = {
            "keywords": q,
            "locale_code": self.LOCALE,
            "page_size": "50",
            "sort": "date",
            # API, aramayı yapan kullanıcının IP/tarayıcı bilgisini zorunlu ister.
            # Yerel tek kullanıcılı kurulumda istek kullanıcının kendi makinesinden çıkar.
            "user_ip": "127.0.0.1",
            "user_agent": "Kerteriz/0.1",
        }
        if location:
            params["location"] = location
        data = await get_json(
            client,
            "GET",
            "https://search.api.careerjet.net/v4/query",
            params=params,
            headers=self._auth,
        )
        if data.get("type") == "LOCATIONS":
            raise SourceError(f"konum anlaşılamadı ({clip(data.get('message'), 100)})")
        cards = []
        for j in data.get("jobs", []):
            title = clip(html_to_text(j.get("title")))
            url = clip(j.get("url"), 2000)
            if not title or not url:
                continue
            loc = clip(j.get("locations"))
            desc = html_to_text(j.get("description"))
            cards.append(
                JobCard(
                    source_id=self.source_id,
                    external_id=hashlib.sha256(url.encode()).hexdigest()[:32],
                    url=url,
                    title=title,
                    company=clip(j.get("company")) or "",
                    location=loc,
                    remote_type=remote_type_of(f"{loc or ''} {desc or ''}"[:300]),
                    raw_text=desc,
                    posted_at=_rfc_date(j.get("date")),
                )
            )
        return cards

    async def fetch(
        self, client: httpx.AsyncClient, queries: list[str], config: dict[str, Any]
    ) -> FetchResult:
        if not queries:
            return FetchResult([], ["arama sorgusu yok (profilde hedef rol ekle)"])
        qs = queries[: self.MAX_QUERIES]
        location = str(config.get("location") or "")
        results = await asyncio.gather(
            *(self._query(client, q, location) for q in qs), return_exceptions=True
        )
        cards: dict[str, JobCard] = {}
        errors: list[str] = []
        _gather_errors(qs, results, cards, errors)
        return FetchResult(list(cards.values())[:MAX_CARDS_PER_SOURCE], errors)


def _rfc_date(value: Any) -> datetime | None:
    """Careerjet tarihi ör. 'Wed, 10 Dec 2026 08:00:00 GMT' ya da ISO."""
    if not value:
        return None
    try:
        from email.utils import parsedate_to_datetime

        d = parsedate_to_datetime(str(value))
        return d if d.tzinfo else d.replace(tzinfo=UTC)
    except (TypeError, ValueError):
        return parse_time(value)
