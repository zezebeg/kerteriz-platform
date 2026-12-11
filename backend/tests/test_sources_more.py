"""Careerjet adaptörü (ağsız). Diğer yeni kaynakların testleri test_sources.py'de."""

from __future__ import annotations

import asyncio
import base64

import httpx

from kerteriz.sources import SCAN_SOURCES, available_adapters

CAREERJET = {
    "type": "JOBS",
    "hits": 1,
    "jobs": [
        {
            "title": "SOC <b>Analisti</b>",
            "company": "Örnek A.Ş.",
            "date": "Wed, 10 Dec 2026 08:00:00 GMT",
            "description": "SIEM, olay müdahalesi. Hibrit çalışma.",
            "locations": "İstanbul",
            "url": "https://jobviewtrack.com/tr-tr/job-1",
        }
    ],
}


def handler(request: httpx.Request) -> httpx.Response:
    p = request.url.params
    if request.url.host == "search.api.careerjet.net":
        auth = base64.b64encode(b"cj-key:").decode()
        assert request.headers["Authorization"] == f"Basic {auth}"
        assert p["locale_code"] == "tr_TR" and p["user_ip"] and p["user_agent"]
        if p.get("location") == "Yok":
            return httpx.Response(200, json={"type": "LOCATIONS", "message": "no match"})
        return httpx.Response(200, json=CAREERJET)
    return httpx.Response(500)


def fetch(queries: list[str], config: dict):
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            return await available_adapters(None, "cj-key")["careerjet"].fetch(c, queries, config)

    return asyncio.run(run())


def test_all_scan_sources_have_adapters() -> None:
    assert set(SCAN_SOURCES) == set(available_adapters("k", "k"))
    assert "careerjet" not in available_adapters("k", None)


def test_careerjet_sends_referer() -> None:
    a = available_adapters(None, "k", "https://example.org")["careerjet"]
    assert a._auth["Referer"] == "https://example.org"
    assert "Referer" not in available_adapters(None, "k")["careerjet"]._auth


def test_careerjet() -> None:
    res = fetch(["SOC analist"], {"location": "İstanbul"})
    c = res.cards[0]
    assert c.title == "SOC Analisti" and c.company == "Örnek A.Ş." and c.location == "İstanbul"
    assert c.remote_type == "hybrid" and c.posted_at.day == 10 and len(c.external_id) == 32
    assert fetch([], {}).errors[0].startswith("arama sorgusu yok")
    assert "konum anlaşılamadı" in fetch(["x"], {"location": "Yok"}).errors[0]
