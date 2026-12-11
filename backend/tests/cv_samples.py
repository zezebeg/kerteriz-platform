"""Testler için küçük CV dosyaları (PDF ve DOCX bellekte üretilir)."""

from __future__ import annotations

import io

from docx import Document

CV_TEXT = "Ada Lovelace\nBackend Geliştirici\nDeneyim: Acme A.Ş. 2022-2024, Python ve PostgreSQL"


def make_pdf(text: str = CV_TEXT) -> bytes:
    """Tek sayfalık, metin katmanı olan en küçük PDF (yalnızca ASCII satırlar)."""
    lines = [ln.encode("ascii", "replace").decode() for ln in text.splitlines()]
    ops = (
        "BT /F1 12 Tf 50 750 Td 14 TL "
        + " ".join(
            "(" + ln.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") + ") '"
            for ln in lines
        )
        + " ET"
    )
    objs = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        "/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        f"<< /Length {len(ops)} >>\nstream\n{ops}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objs, 1):
        offsets.append(out.tell())
        out.write(f"{i} 0 obj\n{body}\nendobj\n".encode())
    xref = out.tell()
    out.write(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode())
    for off in offsets:
        out.write(f"{off:010d} 00000 n \n".encode())
    out.write(
        f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    )
    return out.getvalue()


def make_docx(text: str = CV_TEXT) -> bytes:
    doc = Document()
    for line in text.splitlines():
        doc.add_paragraph(line)
    table = doc.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "Beceri"
    table.cell(0, 1).text = "Kubernetes"
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
