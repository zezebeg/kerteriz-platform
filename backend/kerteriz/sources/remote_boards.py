"""Uzaktan çalışma ilan panoları: Remotive, Himalayas, Jobicy, Remote OK, Arbeitnow.

Hepsi anahtarsız, herkese açık ve belgelenmiş JSON uç noktaları sunar; ilanın tam metni
cevapta gelir. Koşulları: kaynak adı ve ilanın kendi bağlantısı gösterilir (arayüz kaynak
adını ve ilan bağlantısını gösterir), aşırı sık istek yapılmaz (Remotive günde en fazla 4;
bkz. `MIN_INTERVAL_HOURS`).

Yalnızca Türkiye'den başvurulabilecek ilanlar alınır: konum kısıtı yoksa ya da dünya geneli,
Avrupa, EMEA veya Türkiye'yi kapsıyorsa (`turkey_eligible`). Unvan arama sorgularıyla eşleşmeli.
"""

from __future__ import annotations

import re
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
    title_matches,
)

# Kaynak başına iki tarama arası en az süre (saat). Kaynağın kendi isteği.
MIN_INTERVAL_HOURS = {"remotive": 6}

_ELIGIBLE = re.compile(
    r"worldwide|anywhere|global|europe|emea|türkiye|turkey|turkiye|\beu\b|\bcet\b|\beet\b|"
    r"middle east|international",
    re.IGNORECASE,
)


def turkey_eligible(restriction: Any) -> bool:
    """Konum kısıtı Türkiye'den başvuruya izin veriyor mu? Kısıt yoksa evet."""
    if restriction is None:
        return True
    if isinstance(restriction, list | tuple):
        items = [str(x) for x in restriction if str(x).strip()]
        return not items or any(turkey_eligible(x) for x in items)
    text = str(restriction).strip()
    return not text or text.casefold() in {"remote", "remote only"} or bool(_ELIGIBLE.search(text))


def _epoch(value: Any) -> datetime | None:
    try:
        return datetime.fromtimestamp(int(value), tz=UTC)
    except (TypeError, ValueError, OverflowError, OSError):
        return None


class _Board:
    source_id: ClassVar[str]

    async def _items(self, client: httpx.AsyncClient, queries: list[str]) -> list[JobCard]:
        raise NotImplementedError

    async def fetch(
        self, client: httpx.AsyncClient, queries: list[str], config: dict[str, Any]
    ) -> FetchResult:
        try:
            cards = await self._items(client, queries)
        except SourceError as exc:
            return FetchResult([], [str(exc)])
        seen: set[str] = set()
        out = []
        for c in cards:
            if c.external_id in seen or not title_matches(c.title, queries):
                continue
            seen.add(c.external_id)
            out.append(c)
        return FetchResult(out[:MAX_CARDS_PER_SOURCE], [])


def _card(source_id: str, ext: Any, url: Any, title: Any, company: Any, location: Any,
          description: Any, posted: datetime | None) -> JobCard | None:  # fmt: skip
    title = clip(title)
    if not title or ext in (None, ""):
        return None
    loc = clip(location)
    return JobCard(
        source_id=source_id,
        external_id=str(ext),
        url=clip(url, 2000),
        title=title,
        company=clip(company) or "",
        location=loc,
        remote_type="remote",
        raw_text=html_to_text(description),
        posted_at=posted,
    )


class RemotiveAdapter(_Board):
    source_id = "remotive"

    async def _items(self, client: httpx.AsyncClient, queries: list[str]) -> list[JobCard]:
        cards = []
        for q in queries[:5] or [""]:
            data = await get_json(
                client, "GET", "https://remotive.com/api/remote-jobs",
                params={"search": q, "limit": 100},
            )  # fmt: skip
            for j in data.get("jobs", []):
                if not turkey_eligible(j.get("candidate_required_location")):
                    continue
                c = _card(self.source_id, j.get("id"), j.get("url"), j.get("title"),
                          j.get("company_name"), j.get("candidate_required_location"),
                          j.get("description"), parse_time(j.get("publication_date")))  # fmt: skip
                if c:
                    cards.append(c)
        return cards


class HimalayasAdapter(_Board):
    source_id = "himalayas"

    async def _items(self, client: httpx.AsyncClient, queries: list[str]) -> list[JobCard]:
        cards = []
        for q in queries[:5] or [""]:
            data = await get_json(
                client, "GET", "https://himalayas.app/jobs/api/search",
                params={"q": q, "limit": 20},
            )  # fmt: skip
            for j in data.get("jobs", []):
                restriction = j.get("locationRestrictions")
                if not turkey_eligible(restriction):
                    continue
                loc = ", ".join(restriction) if isinstance(restriction, list) else restriction
                c = _card(self.source_id, j.get("guid"), j.get("applicationLink") or j.get("guid"),
                          j.get("title"), j.get("companyName"), loc or "Remote",
                          j.get("description"), _epoch(j.get("pubDate")))  # fmt: skip
                if c:
                    cards.append(c)
        return cards


class JobicyAdapter(_Board):
    source_id = "jobicy"

    async def _items(self, client: httpx.AsyncClient, queries: list[str]) -> list[JobCard]:
        # Arama parametresi geniş eşleşiyor; son ilanlar alınır, unvan süzgeci burada uygulanır.
        data = await get_json(client, "GET", "https://jobicy.com/api/jobs", params={"count": 100})
        cards = []
        for j in data.get("jobs", []):
            if not turkey_eligible(j.get("jobGeo")):
                continue
            c = _card(self.source_id, j.get("id"), j.get("url"), j.get("jobTitle"),
                      j.get("companyName"), j.get("jobGeo"), j.get("jobDescription"),
                      parse_time(j.get("pubDate")))  # fmt: skip
            if c:
                cards.append(c)
        return cards


class RemoteOkAdapter(_Board):
    source_id = "remoteok"

    async def _items(self, client: httpx.AsyncClient, queries: list[str]) -> list[JobCard]:
        data = await get_json(
            client, "GET", "https://remoteok.com/api",
            headers={"User-Agent": "Kerteriz personal job tracker"},
        )  # fmt: skip
        if not isinstance(data, list):
            raise SourceError("beklenmeyen cevap")
        cards = []
        for j in data[1:]:  # ilk öğe yasal bilgilendirme
            if not isinstance(j, dict) or not turkey_eligible(j.get("location")):
                continue
            c = _card(self.source_id, j.get("id"), j.get("url"), j.get("position"),
                      j.get("company"), j.get("location") or "Remote", j.get("description"),
                      parse_time(j.get("date")))  # fmt: skip
            if c:
                cards.append(c)
        return cards


class ArbeitnowAdapter(_Board):
    """Avrupa (çoğu Almanya) panosu; yalnızca uzaktan ilanlar alınır."""

    source_id = "arbeitnow"

    async def _items(self, client: httpx.AsyncClient, queries: list[str]) -> list[JobCard]:
        data = await get_json(client, "GET", "https://www.arbeitnow.com/api/job-board-api")
        cards = []
        for j in data.get("data", []):
            if not j.get("remote"):
                continue
            c = _card(self.source_id, j.get("slug"), j.get("url"), j.get("title"),
                      j.get("company_name"), j.get("location") or "Remote",
                      j.get("description"), _epoch(j.get("created_at")))  # fmt: skip
            if c:
                cards.append(c)
        return cards


BOARD_ADAPTERS: tuple[type[_Board], ...] = (
    RemotiveAdapter,
    HimalayasAdapter,
    JobicyAdapter,
    RemoteOkAdapter,
    ArbeitnowAdapter,
)
