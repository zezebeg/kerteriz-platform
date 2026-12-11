"""Üretilen belgeleri (CV, ön yazı, mail taslağı) Word (DOCX) dosyasına çevirir.

Saf fonksiyonlar: veritabanı ve ağ yok; testte doğrudan çağrılır. Girdi, belgenin
yapılandırılmış içeriğidir (kullanıcı düzenlediyse `edited_content`). Düzenlenmiş içerik
şemaya uymayabilir; bu yüzden her alan savunmacı okunur, eksik bölüm atlanır.
"""

from __future__ import annotations

import io
import re
import unicodedata
from datetime import date
from typing import Any

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

LABELS = {
    "tr": {
        "summary": "Özet",
        "experience": "Deneyim",
        "skills": "Beceriler",
        "education": "Eğitim",
        "certifications": "Sertifikalar",
        "languages": "Diller",
        "projects": "Projeler",
        "present": "Halen",
        "subject": "Konu",
    },
    "en": {
        "summary": "Summary",
        "experience": "Experience",
        "skills": "Skills",
        "education": "Education",
        "certifications": "Certifications",
        "languages": "Languages",
        "projects": "Projects",
        "present": "Present",
        "subject": "Subject",
    },
}
KIND_FILE = {"cv": "CV", "cover_letter": "On-yazi", "email": "Mail"}
_MONTHS_TR = ("Ocak Şubat Mart Nisan Mayıs Haziran Temmuz Ağustos Eylül Ekim Kasım Aralık").split()
_MONTHS_EN = (
    "January February March April May June July August September October November December"
).split()


def _text(value: Any) -> str:
    """`{"text": ...}` ya da düz metin; diğer her şey boş."""
    if isinstance(value, dict):
        value = value.get("text")
    return str(value).strip() if isinstance(value, str | int | float) else ""


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _paragraphs(text: str) -> list[str]:
    return [p.strip() for p in re.split(r"\n\s*\n|\n", text) if p.strip()]


def _new_document() -> Any:
    doc = Document()
    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(11)
    for section in doc.sections:
        section.top_margin = section.bottom_margin = Pt(54)
        section.left_margin = section.right_margin = Pt(60)
    return doc


def _contact_line(contact: dict[str, Any] | None) -> str:
    if not contact:
        return ""
    keys = ("email", "phone", "city", "linkedin_url", "github_url", "website_url")
    return " · ".join(str(contact[k]) for k in keys if contact.get(k))


def _dates(item: dict[str, Any], present: str) -> str:
    start, end = _text(item.get("start")), _text(item.get("end"))
    if not start and not end:
        return ""
    return f"{start or '?'} – {end or present}"


def _cv(doc: Any, c: dict[str, Any], lang: str, name: str, contact: dict | None) -> None:
    lab = LABELS[lang]
    if name:
        doc.add_heading(name, level=0)
    if headline := _text(c.get("headline")):
        p = doc.add_paragraph()
        p.add_run(headline).bold = True
    if line := _contact_line(contact):
        doc.add_paragraph(line)

    if summary := _text(c.get("summary")):
        doc.add_heading(lab["summary"], level=1)
        doc.add_paragraph(summary)

    experience = [e for e in _list(c.get("experience")) if isinstance(e, dict)]
    if experience:
        doc.add_heading(lab["experience"], level=1)
        for e in experience:
            head = " — ".join(x for x in (_text(e.get("title")), _text(e.get("organization"))) if x)
            p = doc.add_paragraph()
            p.add_run(head).bold = True
            if when := _dates(e, lab["present"]):
                p.add_run(f"  ({when})").italic = True
            for b in _list(e.get("bullets")):
                if t := _text(b):
                    doc.add_paragraph(t, style="List Bullet")

    skills = [
        s
        for s in (
            _text(x.get("name") if isinstance(x, dict) else x) for x in _list(c.get("skills"))
        )
        if s
    ]
    if skills:
        doc.add_heading(lab["skills"], level=1)
        doc.add_paragraph(", ".join(skills))

    for key in ("education", "certifications", "languages", "projects"):
        entries = [t for t in (_text(x) for x in _list(c.get(key))) if t]
        if entries:
            doc.add_heading(lab[key], level=1)
            for t in entries:
                doc.add_paragraph(t, style="List Bullet")


def _today(lang: str, today: date) -> str:
    if lang == "tr":
        return f"{today.day} {_MONTHS_TR[today.month - 1]} {today.year}"
    return f"{_MONTHS_EN[today.month - 1]} {today.day}, {today.year}"


def _cover_letter(
    doc: Any, c: dict[str, Any], lang: str, name: str, contact: dict | None, today: date
) -> None:
    if name:
        doc.add_heading(name, level=1)
    if line := _contact_line(contact):
        doc.add_paragraph(line)
    p = doc.add_paragraph(_today(lang, today))
    p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    paragraphs = _paragraphs(_text(c.get("body")))
    for t in paragraphs:
        doc.add_paragraph(t)
    # Gövde imzayla bitmiyorsa adı ekle
    if name and not (paragraphs and name.casefold() in paragraphs[-1].casefold()):
        doc.add_paragraph(name)


def _email(doc: Any, c: dict[str, Any], lang: str) -> None:
    if subject := _text(c.get("subject")):
        p = doc.add_paragraph()
        p.add_run(f"{LABELS[lang]['subject']}: ").bold = True
        p.add_run(subject)
    for t in _paragraphs(_text(c.get("body"))):
        doc.add_paragraph(t)


def build_docx(
    kind: str,
    language: str,
    content: dict[str, Any],
    *,
    full_name: str | None = None,
    contact: dict[str, Any] | None = None,
    today: date | None = None,
) -> bytes:
    lang = language if language in LABELS else "tr"
    name = (full_name or "").strip()
    doc = _new_document()
    if kind == "cv":
        _cv(doc, content, lang, name, contact)
    elif kind == "cover_letter":
        _cover_letter(doc, content, lang, name, contact, today or date.today())
    elif kind == "email":
        _email(doc, content, lang)
    else:
        raise ValueError(f"bilinmeyen belge türü: {kind}")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def ascii_slug(text: str | None, limit: int = 40) -> str:
    """Dosya adı için: Türkçe harfleri sadeleştirir, yalnızca A-Z 0-9 ve '-' bırakır."""
    text = (text or "").translate(str.maketrans("ıİ", "iI"))
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-")[:limit].strip("-")


def docx_filename(kind: str, language: str, company: str | None) -> str:
    parts = [KIND_FILE.get(kind, "Belge"), ascii_slug(company), language.upper()]
    return "_".join(p for p in parts if p) + ".docx"
