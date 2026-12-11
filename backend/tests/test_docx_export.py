"""Belge → Word dönüşümü (veritabanısız)."""

from __future__ import annotations

import io
from datetime import date

import pytest
from docx import Document

from kerteriz.docx_export import ascii_slug, build_docx, docx_filename

CV = {
    "headline": {"text": "SOC Analyst", "sources": ["P1"]},
    "summary": {"text": "Ağ güvenliği odaklı.", "sources": ["P1"]},
    "experience": [
        {
            "title": "IT Destek",
            "organization": "Beta",
            "start": "2024-01",
            "end": None,
            "bullets": [{"text": "SIEM alarmlarını izledi.", "sources": ["P1"]}],
        }
    ],
    "skills": [{"name": "Wireshark", "sources": ["P2"]}, {"name": "Linux", "sources": ["P2"]}],
    "education": [{"item_ref": "P3", "text": "Bilgisayar Mühendisliği"}],
    "certifications": [],
    "languages": [{"item_ref": "P4", "text": "İngilizce (B1)"}],
    "projects": [],
}


def paragraphs(data: bytes) -> list[tuple[str, str]]:
    return [(p.style.name, p.text) for p in Document(io.BytesIO(data)).paragraphs]


def test_cv_sections_and_bullets() -> None:
    ps = paragraphs(
        build_docx(
            "cv", "tr", CV, full_name="Ada Lovelace", contact={"email": "a@b.c", "city": "Ankara"}
        )
    )
    texts = [t for _, t in ps]
    assert ps[0] == ("Title", "Ada Lovelace")
    assert "a@b.c · Ankara" in texts
    for heading in ("Özet", "Deneyim", "Beceriler", "Eğitim", "Diller"):
        assert ("Heading 1", heading) in ps
    assert "Sertifikalar" not in texts  # boş bölüm atlanır
    assert "IT Destek — Beta  (2024-01 – Halen)" in texts
    assert ("List Bullet", "SIEM alarmlarını izledi.") in ps
    assert "Wireshark, Linux" in texts


def test_english_labels() -> None:
    texts = [t for _, t in paragraphs(build_docx("cv", "en", CV))]
    assert "Experience" in texts and "IT Destek — Beta  (2024-01 – Present)" in texts


def test_cover_letter_and_email() -> None:
    body = "Sayın Yetkili,\n\nPozisyona başvuruyorum.\n\nSaygılarımla,"
    ps = paragraphs(
        build_docx(
            "cover_letter", "tr", {"body": body}, full_name="Ada Lovelace", today=date(2026, 12, 11)
        )
    )
    texts = [t for _, t in ps]
    assert "11 Aralık 2026" in texts
    assert texts[-3:] == ["Pozisyona başvuruyorum.", "Saygılarımla,", "Ada Lovelace"]
    mail = [t for _, t in paragraphs(build_docx("email", "en", {"subject": "Hi", "body": "Hello"}))]
    assert mail == ["Subject: Hi", "Hello"]


def test_edited_content_with_odd_shape_does_not_crash() -> None:
    odd = {"headline": "düz metin", "experience": "bozuk", "skills": ["Python", 3, None]}
    texts = [t for _, t in paragraphs(build_docx("cv", "tr", odd))]
    assert "düz metin" in texts and "Python, 3" in texts
    with pytest.raises(ValueError):
        build_docx("fax", "tr", {})


def test_filenames() -> None:
    assert ascii_slug("Işık Yazılım A.Ş.") == "Isik-Yazilim-A-S"
    assert docx_filename("cv", "tr", "Işık Yazılım") == "CV_Isik-Yazilim_TR.docx"
    assert docx_filename("cover_letter", "en", None) == "On-yazi_EN.docx"
