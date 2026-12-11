"""İlan kaynağı adaptörleri. Yeni kaynak = yeni adaptör + `available_adapters` kaydı."""

from __future__ import annotations

from kerteriz.sources.ats import (
    AshbyAdapter,
    GreenhouseAdapter,
    LeverAdapter,
    SmartRecruitersAdapter,
)
from kerteriz.sources.base import FetchResult, JobCard, SourceAdapter, SourceError
from kerteriz.sources.boards import CareerjetAdapter
from kerteriz.sources.jooble import JoobleAdapter
from kerteriz.sources.remote_boards import BOARD_ADAPTERS

# Taramayla toplanan kaynaklar (API).
SCAN_SOURCES = (
    "jooble",
    "careerjet",
    "greenhouse",
    "lever",
    "ashby",
    "smartrecruiters",
    *(a.source_id for a in BOARD_ADAPTERS),
)


def available_adapters(
    jooble_key: str | None,
    careerjet_key: str | None = None,
    careerjet_referer: str | None = None,
) -> dict[str, SourceAdapter]:
    adapters: dict[str, SourceAdapter] = {
        "greenhouse": GreenhouseAdapter(),
        "lever": LeverAdapter(),
        "ashby": AshbyAdapter(),
        "smartrecruiters": SmartRecruitersAdapter(),
        **{a.source_id: a() for a in BOARD_ADAPTERS},
    }
    if jooble_key:
        adapters["jooble"] = JoobleAdapter(jooble_key)
    if careerjet_key:
        adapters["careerjet"] = CareerjetAdapter(careerjet_key, careerjet_referer)
    return adapters


__all__ = [
    "SCAN_SOURCES",
    "FetchResult",
    "JobCard",
    "SourceAdapter",
    "SourceError",
    "available_adapters",
]
