import io
import zipfile

import pytest
from cv_samples import CV_TEXT, make_docx, make_pdf

from kerteriz.cv_text import MAX_BYTES, MAX_CHARS, CVTextError, extract_text


def test_pdf() -> None:
    kind, text = extract_text(make_pdf())
    assert kind == "pdf" and "Ada Lovelace" in text and "PostgreSQL" in text


def test_docx_with_table() -> None:
    kind, text = extract_text(make_docx())
    assert kind == "docx" and "Backend" in text and "Beceri | Kubernetes" in text


def test_txt_utf8() -> None:
    kind, text = extract_text("Begüm Şahin — Yazılım Geliştirici, İzmir".encode())
    assert kind == "txt" and "İzmir" in text


def test_long_text_truncated() -> None:
    assert len(extract_text(("a" * 100 + "\n").encode() * 1000)[1]) == MAX_CHARS


@pytest.mark.parametrize(
    "blob",
    [
        make_pdf("x"),  # metin yok gibi (taranmış PDF)
        b"\x89PNG\r\n\x1a\n" + b"\x00" * 100,  # resim
        b"%PDF-1.4 bozuk",
        b"a" * (MAX_BYTES + 1),
    ],
    ids=["bos-metin", "png", "bozuk-pdf", "cok-buyuk"],
)
def test_rejected(blob: bytes) -> None:
    with pytest.raises(CVTextError):
        extract_text(blob)


def test_zip_that_is_not_docx_rejected() -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("a.txt", CV_TEXT)
    with pytest.raises(CVTextError, match="Desteklenmeyen"):
        extract_text(buf.getvalue())
