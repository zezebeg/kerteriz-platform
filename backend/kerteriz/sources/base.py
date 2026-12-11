"""Kaynak adaptörlerinin ortak parçaları: ilan kartı şeması, adaptör arayüzü, yardımcılar.

Her kaynak (Jooble, Greenhouse, Lever, Ashby...) kendi API cevabını `JobCard` listesine
çevirir; toplama katmanı yalnızca bu şemayı bilir. Toplama
deterministiktir ve LLM'e bağlı değildir.

Kaynaktan gelen her alan GÜVENİLMEYEN veridir: HTML düz metne çevrilir, uzunluklar kırpılır.
İstek adresleri sabit API kökleri + doğrulanmış şirket kısa adıyla kurulur (SSRF yok).
"""

from __future__ import annotations

import html
import re
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime
from html.parser import HTMLParser
from typing import Any, ClassVar, Protocol

import httpx

MAX_RAW_CHARS = 50_000
SNIPPET_CHARS = 300
MAX_CARDS_PER_SOURCE = 200
# Şirket kısa adı: yalnızca adres yolunda güvenli karakterler.
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")


class SourceError(Exception):
    """Kaynağa ulaşılamadı ya da cevap beklenen biçimde değil (tarama kaydına yazılır)."""


@dataclass(frozen=True)
class JobCard:
    source_id: str
    external_id: str
    url: str | None
    title: str
    company: str
    location: str | None
    remote_type: str = "unknown"  # onsite | hybrid | remote | unknown
    raw_text: str | None = None
    posted_at: datetime | None = None

    @property
    def snippet(self) -> str | None:
        if not self.raw_text:
            return None
        return self.raw_text[:SNIPPET_CHARS]


@dataclass
class FetchResult:
    cards: list[JobCard]
    errors: list[str]


class SourceAdapter(Protocol):
    source_id: ClassVar[str]

    async def fetch(
        self, client: httpx.AsyncClient, queries: list[str], config: dict[str, Any]
    ) -> FetchResult: ...


# ---------------------------------------------------------------------------
# Yardımcılar
# ---------------------------------------------------------------------------
class _TextExtractor(HTMLParser):
    _BLOCK = {"p", "br", "li", "div", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "ul", "ol"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        if tag in ("script", "style"):
            self._skip += 1
        elif tag in self._BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style") and self._skip:
            self._skip -= 1
        elif tag in self._BLOCK:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.parts.append(data)


def html_to_text(value: str | None) -> str | None:
    """HTML'i düz metne çevirir. Greenhouse içeriği kaçışlı HTML olarak gelir (&lt;p&gt;)."""
    if not value:
        return None
    if "&lt;" in value:
        value = html.unescape(value)
    parser = _TextExtractor()
    parser.feed(value)
    parser.close()
    text = "".join(parser.parts)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\s*\n\s*", "\n", text).strip()
    return text[:MAX_RAW_CHARS] or None


def clip(value: Any, limit: int = 300) -> str | None:
    if value is None:
        return None
    text = re.sub(r"\s+", " ", str(value)).strip()
    return text[:limit] or None


def remote_type_of(value: Any) -> str:
    v = str(value or "").casefold().replace("-", "").replace(" ", "")
    if "hybrid" in v or "hibrit" in v:
        return "hybrid"
    if "remote" in v or "uzaktan" in v:
        return "remote"
    if "onsite" in v or "office" in v or "ofis" in v:
        return "onsite"
    return "unknown"


def parse_time(value: Any) -> datetime | None:
    if value is None or value == "":
        return None
    try:
        if isinstance(value, int | float):  # Lever: milisaniye
            return datetime.fromtimestamp(value / 1000, tz=UTC)
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (ValueError, OverflowError, OSError):
        return None


# Unvanlarda çok sık geçen, tek başına eşleşme sebebi olmaması gereken kelimeler.
_GENERIC = {
    "senior", "junior", "lead", "staff", "principal", "intern", "mid", "sr", "jr",
    "developer", "engineer", "engineering", "specialist", "manager", "and", "the", "for",
    "kıdemli", "uzman", "uzmanı", "geliştirici", "mühendis", "mühendisi", "stajyer", "ve",
    "analyst", "analist", "analisti", "consultant", "danışman", "danışmanı", "expert",
}  # fmt: skip


def _words(text: str) -> list[str]:
    text = unicodedata.normalize("NFKC", text).casefold()
    return [w for w in re.split(r"\W+", text) if w]


# Kıdemli unvanlar: tarama ayarı ("Kıdemli ilanları alma") ve liste filtresi aynı listeyi kullanır.
# Python (`\b`) ve PostgreSQL (`\m`/`\M`, büyük/küçük harf duyarsız `~*`) için aynı kelimeler.
SENIOR_WORDS = (
    "senior", "sr", "staff", "principal", "lead", "head of", "director", "manager",
    "kıdemli", "kidemli", "müdür", "mudur", "yönetici",
)  # fmt: skip
_SENIOR_RE = re.compile(r"\b(" + "|".join(re.escape(w) for w in SENIOR_WORDS) + r")\b", re.I)
SENIOR_PG_PATTERN = r"\m(" + "|".join(SENIOR_WORDS) + r")\M"


def is_senior(title: str | None) -> bool:
    if not title:
        return False
    return bool(_SENIOR_RE.search(unicodedata.normalize("NFKC", title)))


def title_matches(title: str, queries: list[str]) -> bool:
    """ATS kaynakları şirketin tüm ilanlarını verir; hedef rollerle ilgili olanları seçer.

    Sorgu yoksa hepsi geçer. Sorgu bütün olarak unvanda geçiyorsa ya da sorgunun genel
    olmayan (ör. "backend", "data", "python") bir kelimesi unvanda varsa eşleşir.
    """
    if not queries:
        return True
    t_words = set(_words(title))
    t_norm = " ".join(_words(title))
    for q in queries:
        q_words = _words(q)
        if q_words and " ".join(q_words) in t_norm:
            return True
        if {w for w in q_words if len(w) >= 2 and w not in _GENERIC} & t_words:
            return True
    return False


async def get_json(client: httpx.AsyncClient, method: str, url: str, **kwargs: Any) -> Any:
    try:
        r = await client.request(method, url, **kwargs)
    except httpx.HTTPError as exc:
        raise SourceError(f"ulaşılamadı ({type(exc).__name__})") from exc
    if r.status_code == 404:
        raise SourceError("bulunamadı (404); kısa adı kontrol et")
    if r.status_code >= 400:
        raise SourceError(f"HTTP {r.status_code}")
    try:
        return r.json()
    except ValueError as exc:
        raise SourceError("cevap JSON değil") from exc
