"""Yüklenen CV dosyasından düz metin çıkarma (PDF, DOCX, TXT).

Çıkan metin GÜVENİLMEYEN veridir; LLM istemine yalnızca `<cv_metni>` bloğunda girer.
Taranmış (resim) PDF'lerden metin çıkmaz; bu durumda kullanıcıdan metni yapıştırması istenir.
"""

from __future__ import annotations

import io
import zipfile

MAX_BYTES = 5 * 1024 * 1024
MAX_PAGES = 20
MAX_CHARS = 40_000


class CVTextError(Exception):
    """Kullanıcıya gösterilebilir mesaj taşır."""


def detect_kind(blob: bytes) -> str:
    if blob.startswith(b"%PDF-"):
        return "pdf"
    if blob.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(io.BytesIO(blob)) as z:
                if "word/document.xml" in z.namelist():
                    return "docx"
        except zipfile.BadZipFile:
            pass
        raise CVTextError("Desteklenmeyen dosya. PDF, DOCX ya da TXT yükle.")
    try:
        blob.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise CVTextError("Desteklenmeyen dosya. PDF, DOCX ya da TXT yükle.") from exc
    return "txt"


def _pdf(blob: bytes) -> str:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(io.BytesIO(blob))
        if reader.is_encrypted:
            raise CVTextError("PDF şifreli. Şifresiz bir kopyasını yükle.")
        return "\n".join((p.extract_text() or "") for p in reader.pages[:MAX_PAGES])
    except PdfReadError as exc:
        raise CVTextError("PDF okunamadı.") from exc


def _docx(blob: bytes) -> str:
    from docx import Document

    doc = Document(io.BytesIO(blob))
    lines = [p.text for p in doc.paragraphs]
    for table in doc.tables:
        for row in table.rows:
            lines.append(" | ".join(c.text for c in row.cells))
    return "\n".join(lines)


def extract_text(blob: bytes) -> tuple[str, str]:
    """(tür, metin) döner. Metin boşsa CVTextError."""
    if len(blob) > MAX_BYTES:
        raise CVTextError("Dosya 5 MB'tan büyük.")
    kind = detect_kind(blob)
    text = {"pdf": _pdf, "docx": _docx, "txt": lambda b: b.decode("utf-8")}[kind](blob)
    text = "\n".join(line.rstrip() for line in text.replace("\x00", "").splitlines())
    text = text.strip()
    if len(text) < 20:
        raise CVTextError(
            "Dosyadan metin çıkarılamadı (taranmış PDF olabilir). CV metnini yapıştırmayı dene."
        )
    return kind, text[:MAX_CHARS]
