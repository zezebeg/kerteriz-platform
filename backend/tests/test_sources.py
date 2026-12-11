"""Kaynak adaptörleri: örnek API cevaplarıyla, internete çıkmadan."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from kerteriz.scans import SourceConfig, card_fingerprint
from kerteriz.sources import available_adapters
from kerteriz.sources.base import html_to_text, is_senior, remote_type_of, title_matches

GREENHOUSE = {
    "jobs": [
        {
            "id": 101,
            "title": "Senior Backend Engineer",
            "absolute_url": "https://boards.greenhouse.io/acme/jobs/101",
            "location": {"name": "Remote - EMEA"},
            "updated_at": "2026-12-01T10:00:00-05:00",
            "company_name": "Acme",
            "content": (
                "&lt;p&gt;Python &amp;amp; PostgreSQL&lt;/p&gt;"
                "&lt;ul&gt;&lt;li&gt;APIs&lt;/li&gt;&lt;/ul&gt;"
            ),
        },
        {"id": 102, "title": "Office Manager", "location": {"name": "Berlin"}},
    ]
}
LEVER = [
    {
        "id": "abc-1",
        "text": "Backend Developer",
        "hostedUrl": "https://jobs.lever.co/acme/abc-1",
        "categories": {"location": "Istanbul", "commitment": "Full-time"},
        "workplaceType": "hybrid",
        "createdAt": 1764500000000,
        "descriptionPlain": "Biz bir ödeme şirketiyiz.",
        "lists": [{"text": "Gereksinimler", "content": "<li>Go</li><li>Kafka</li>"}],
    }
]
ASHBY = {
    "jobs": [
        {
            "id": "a1",
            "title": "Data Engineer",
            "location": "Amsterdam",
            "workplaceType": "OnSite",
            "jobUrl": "https://jobs.ashbyhq.com/acme/a1",
            "publishedAt": "2026-11-30T08:00:00.000+00:00",
            "descriptionPlain": "Spark ve dbt.",
        },
        {"id": "a2", "title": "Hidden", "isListed": False},
    ]
}
JOOBLE = {
    "totalCount": 1,
    "jobs": [
        {
            "id": 555,
            "title": "<b>Backend</b> Geliştirici",
            "location": "İstanbul",
            "snippet": "&nbsp;Python ile <b>backend</b>...",
            "company": "Beta A.Ş.",
            "link": "https://jooble.org/desc/555",
            "type": "Tam zamanlı",
            "updated": "2026-12-05T00:00:00.0000000",
        }
    ],
}


SMARTR = {
    "content": [
        {
            "id": "sr1",
            "name": "SOC Analyst",
            "company": {"name": "Acme TR"},
            "location": {"city": "Ankara", "country": "tr"},
            "releasedDate": "2026-12-10T10:00:00Z",
        },
        {"id": "sr2", "name": "Muhasebe Uzmanı", "location": {"city": "İstanbul"}},
    ]
}
SMARTR_DETAIL = {
    "postingUrl": "https://jobs.smartrecruiters.com/acme/sr1-soc-analyst",
    "jobAd": {
        "sections": {
            "jobDescription": {"text": "<p>SIEM izleme</p>"},
            "qualifications": {"text": "<ul><li>Splunk</li></ul>"},
        }
    },
}
REMOTIVE = {
    "jobs": [
        {
            "id": 1,
            "url": "https://remotive.com/j/1",
            "title": "SOC Analyst",
            "company_name": "R1",
            "candidate_required_location": "Worldwide",
            "description": "<p>Tam metin</p>",
            "publication_date": "2026-12-10T10:00:00",
        },
        {
            "id": 2,
            "url": "https://remotive.com/j/2",
            "title": "SOC Analyst II",
            "company_name": "R2",
            "candidate_required_location": "USA Only",
            "description": "x",
        },
    ]
}
HIMALAYAS = {
    "jobs": [
        {
            "guid": "https://himalayas.app/c/a/jobs/soc",
            "title": "SOC Analyst",
            "companyName": "H1",
            "locationRestrictions": ["Turkey", "Germany"],
            "description": "<p>H metin</p>",
            "pubDate": 1796994465,
        },
        {
            "guid": "https://himalayas.app/c/b/jobs/soc",
            "title": "SOC Analyst",
            "companyName": "H2",
            "locationRestrictions": ["United States"],
            "description": "x",
        },
    ]
}
JOBICY = {
    "jobs": [
        {
            "id": 7,
            "url": "https://jobicy.com/jobs/7",
            "jobTitle": "Security Analyst (SOC)",
            "companyName": "J1",
            "jobGeo": "EMEA",
            "jobDescription": "<p>J metin</p>",
            "pubDate": "2026-12-11T09:00:00+00:00",
        },
        {
            "id": 8,
            "url": "https://jobicy.com/jobs/8",
            "jobTitle": "Sales Manager",
            "companyName": "J2",
            "jobGeo": "Anywhere",
            "jobDescription": "x",
        },
    ]
}
REMOTEOK = [
    {"legal": "API Terms of Service"},
    {
        "id": "9",
        "url": "https://remoteok.com/remote-jobs/9",
        "position": "SOC Analyst",
        "company": "O1",
        "location": "",
        "description": "<p>O metin</p>",
        "date": "2026-12-10T12:40:22+00:00",
    },
]
ARBEITNOW = {
    "data": [
        {
            "slug": "soc-a",
            "url": "https://www.arbeitnow.com/jobs/soc-a",
            "title": "SOC Analyst",
            "company_name": "A1",
            "remote": True,
            "location": "Berlin",
            "description": "<p>A</p>",
            "created_at": 1796990460,
        },
        {
            "slug": "soc-b",
            "url": "https://www.arbeitnow.com/jobs/soc-b",
            "title": "SOC Analyst",
            "company_name": "A2",
            "remote": False,
            "location": "Köln",
            "description": "x",
        },
    ]
}


def handler(request: httpx.Request) -> httpx.Response:
    host, path = request.url.host, request.url.path
    if host == "boards-api.greenhouse.io":
        if path.endswith("/acme/jobs"):
            assert request.url.params["content"] == "true"
            return httpx.Response(200, json=GREENHOUSE)
        return httpx.Response(404)
    if host == "api.lever.co":
        return httpx.Response(200, json=LEVER)
    if host == "api.ashbyhq.com":
        return httpx.Response(200, json=ASHBY)
    if host == "jooble.org":
        assert request.method == "POST" and path == "/api/test-key"
        body = json.loads(request.content)
        assert body["location"] == "Istanbul"
        return httpx.Response(200, json=JOOBLE)
    if host == "api.smartrecruiters.com":
        if path.endswith("/acme/postings"):
            assert request.url.params["country"] == "tr"
            return httpx.Response(200, json=SMARTR)
        if path.endswith("/acme/postings/sr1"):
            return httpx.Response(200, json=SMARTR_DETAIL)
        return httpx.Response(404)
    if host == "remotive.com":
        return httpx.Response(200, json=REMOTIVE)
    if host == "himalayas.app":
        return httpx.Response(200, json=HIMALAYAS)
    if host == "jobicy.com":
        return httpx.Response(200, json=JOBICY)
    if host == "remoteok.com":
        return httpx.Response(200, json=REMOTEOK)
    if host == "www.arbeitnow.com":
        return httpx.Response(200, json=ARBEITNOW)
    return httpx.Response(500)


def fetch(source: str, queries: list[str], config: dict):
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            return await available_adapters("test-key")[source].fetch(c, queries, config)

    return asyncio.run(run())


def test_greenhouse_maps_and_filters_by_role() -> None:
    res = fetch("greenhouse", ["Backend Developer"], {"company_slugs": ["acme", "yok"]})
    assert [c.title for c in res.cards] == ["Senior Backend Engineer"]
    c = res.cards[0]
    assert c.external_id == "acme:101" and c.company == "Acme"
    assert c.remote_type == "remote"
    assert c.raw_text == "Python & PostgreSQL\nAPIs"
    assert c.posted_at is not None
    # Bulunamayan şirket taramayı durdurmaz, hata olarak raporlanır
    assert res.errors == ["yok: bulunamadı (404); kısa adı kontrol et"]


def test_greenhouse_without_queries_takes_all() -> None:
    res = fetch("greenhouse", [], {"company_slugs": ["acme"]})
    assert len(res.cards) == 2


def test_lever_and_ashby() -> None:
    lever = fetch("lever", ["backend"], {"company_slugs": ["acme"]}).cards
    assert lever[0].remote_type == "hybrid" and lever[0].company == "acme"
    assert "Gereksinimler" in lever[0].raw_text and "Kafka" in lever[0].raw_text
    ashby = fetch("ashby", [], {"company_slugs": ["acme"]}).cards
    assert [c.external_id for c in ashby] == ["acme:a1"]  # listelenmeyen ilan atlanır
    assert ashby[0].remote_type == "onsite"


def test_ats_needs_companies() -> None:
    res = fetch("lever", ["backend"], {})
    assert res.cards == [] and res.errors == ["şirket listesi boş"]


def test_jooble() -> None:
    res = fetch("jooble", ["backend"], {"location": "Istanbul"})
    c = res.cards[0]
    assert c.title == "Backend Geliştirici" and c.company == "Beta A.Ş."
    assert c.raw_text.startswith("Python ile backend")
    assert fetch("jooble", [], {}).errors[0].startswith("arama sorgusu yok")


def test_jooble_needs_key() -> None:
    assert "jooble" not in available_adapters(None)


def test_unreachable_source_is_reported() -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("yok")

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(boom)) as c:
            return await available_adapters(None)["ashby"].fetch(c, [], {"company_slugs": ["x"]})

    res = asyncio.run(run())
    assert res.cards == [] and "ulaşılamadı" in res.errors[0]


@pytest.mark.parametrize(
    ("title", "queries", "ok"),
    [
        ("Senior Backend Engineer", ["Backend Developer"], True),
        ("Kıdemli Python Geliştirici", ["Python"], True),
        ("Office Manager", ["Backend Developer"], False),
        ("Frontend Engineer", ["Backend Developer"], False),  # yalnızca genel kelime ortak
        ("Data Scientist", ["veri bilimci", "data"], True),
        ("Anything", [], True),
        ("Financial Analyst", ["security analyst"], False),  # yalnızca "analyst" ortak
        ("SOC Analyst L1", ["security analyst", "SOC"], True),
    ],
)
def test_title_matches(title, queries, ok) -> None:
    assert title_matches(title, queries) is ok


def test_html_and_remote_helpers() -> None:
    assert html_to_text("<script>x()</script><p>a</p><p>b &amp; c</p>") == "a\nb & c"
    assert html_to_text(None) is None
    assert remote_type_of("Remote - EMEA") == "remote"
    assert remote_type_of("Hibrit") == "hybrid"
    assert remote_type_of(None) == "unknown"


def test_source_config_validates_slugs() -> None:
    assert SourceConfig(company_slugs=[" GitLab ", "gitlab", ""]).company_slugs == ["gitlab"]
    for bad in ["../admin", "a/b", "x?y=1", "a b"]:
        with pytest.raises(ValueError):
            SourceConfig(company_slugs=[bad])


def test_fingerprint_merges_same_job_across_sources() -> None:
    gh = fetch("greenhouse", [], {"company_slugs": ["acme"]}).cards[0]
    same = type(gh)(
        source_id="lever",
        external_id="acme:zzz",
        url=None,
        title="senior backend engineer",
        company="ACME",
        location="Remote – EMEA",
    )
    assert card_fingerprint(gh) == card_fingerprint(same)
    jooble = fetch("jooble", ["backend"], {"location": "Istanbul"}).cards[0]
    no_company = type(jooble)(**{**jooble.__dict__, "company": ""})
    assert card_fingerprint(no_company).startswith("src:")


@pytest.mark.parametrize(
    ("title", "senior"),
    [
        ("Senior Security Engineer", True),
        ("Sr. SOC Analyst", True),
        ("IT Manager", True),
        ("Head of IT", True),
        ("Team Lead, Support", True),
        ("Kıdemli Sistem Uzmanı", True),
        ("SOC Analyst", False),
        ("Junior Network Engineer", False),
        ("Leading Edge Support Engineer", False),
        ("IT Destek Uzmanı", False),
        (None, False),
    ],
)
def test_is_senior(title, senior) -> None:
    assert is_senior(title) is senior


def test_smartrecruiters_turkey_with_full_text() -> None:
    res = fetch("smartrecruiters", ["SOC Analyst"], {"company_slugs": ["acme"]})
    assert res.errors == []
    (c,) = res.cards
    assert c.external_id == "acme:sr1" and c.company == "Acme TR" and c.location == "Ankara, tr"
    assert c.url == "https://jobs.smartrecruiters.com/acme/sr1-soc-analyst"
    assert c.raw_text == "SIEM izleme\n\nSplunk"


@pytest.mark.parametrize(
    ("source", "company", "text"),
    [
        ("remotive", "R1", "Tam metin"),
        ("himalayas", "H1", "H metin"),
        ("jobicy", "J1", "J metin"),
        ("remoteok", "O1", "O metin"),
        ("arbeitnow", "A1", "A"),
    ],
)
def test_remote_boards_keep_turkey_eligible_matches(source, company, text) -> None:
    res = fetch(source, ["SOC Analyst"], {})
    assert res.errors == []
    assert [c.company for c in res.cards] == [company]  # kısıtlı konum / uzaktan değil / unvan
    c = res.cards[0]
    assert c.source_id == source and c.remote_type == "remote" and c.raw_text == text
    assert c.url and c.url.startswith("https://")


@pytest.mark.parametrize(
    ("value", "ok"),
    [(None, True), ("", True), ("Worldwide", True), ("Europe only", True), ("EMEA", True),
     ("Türkiye", True), (["Turkey", "Germany"], True), ("USA Only", False),
     (["United States"], False), ("UK Only", False), ("Remote", True), ("US Remote", False)],
)  # fmt: skip
def test_turkey_eligible(value, ok) -> None:
    from kerteriz.sources.remote_boards import turkey_eligible

    assert turkey_eligible(value) is ok
