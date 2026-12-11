"""İlana özel CV, ön yazı ve mail taslağı — YALNIZCA kullanıcı butona basınca.

`POST /jobs/{job_id}/documents` bir üretim görevi açar. İstemde profil öğeleri P1, P2...
referanslarıyla verilir; gerçek kimlikler görev girdisinde saklanır.
Cevap gelince uygulama şunları ZORLAR (şemanın ötesinde):
  * Her P# referansı istemde verilmiş bir öğeye işaret eder; uydurma referans → reddedilir.
  * CV için her parçanın hangi profil öğesine dayandığı `source_map`'e yazılır.
  * Mail alıcısı yalnızca ilan metninde açıkça geçiyorsa kabul edilir.
  * Çıktı dili istenen dil olmalı.
Mail gönderilmez; taslak kopyalanır. İletişim bilgileri isteme hiç girmez.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

import psycopg
from fastapi import APIRouter, HTTPException, Response, status
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, model_validator

from kerteriz.auth import CurrentUser
from kerteriz.deps import Cipher, UserDB
from kerteriz.docx_export import DOCX_MIME, build_docx, docx_filename
from kerteriz.llm import LLMOutputError
from kerteriz.llm.contracts import jobs_block
from kerteriz.llm_tasks import TaskOut, create_task, on_complete
from kerteriz.profile import audit, decrypt_contact
from kerteriz.scoring import build_profile_block, fmt_dates

router = APIRouter(tags=["documents"])

Kind = Literal["cv", "cover_letter", "email"]
Lang = Literal["tr", "en"]
LANG_NAMES = {"tr": "Türkçe", "en": "İngilizce"}
TASK_OF = {"cv": "generate_cv", "cover_letter": "generate_cover_letter", "email": "generate_email"}


class GenerateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Kind
    language: Lang = "tr"
    tone: Literal["formal", "warm", "concise"] = "formal"  # yalnızca ön yazı
    email_context: Literal["initial", "follow_up"] = "initial"  # yalnızca mail
    days_since: Annotated[int, Field(ge=1, le=365)] | None = None

    @model_validator(mode="after")
    def _follow_up_needs_days(self):
        if self.kind == "email" and self.email_context == "follow_up" and not self.days_since:
            raise ValueError("follow_up için days_since gerekli")
        return self


class DocumentOut(BaseModel):
    id: UUID
    job_id: UUID
    kind: Kind
    language: Lang
    content: dict[str, Any]
    edited_content: dict[str, Any] | None
    source_map: dict[str, Any] | None
    llm_task_id: UUID | None
    created_at: datetime
    updated_at: datetime


class DocumentEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    edited_content: dict[str, Any] | None


async def profile_items_block(db: psycopg.AsyncConnection) -> tuple[str, dict[str, str]]:
    async with db.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            "select id, kind::text, data, text_tr, text_en, skills, start_date, end_date "
            "from public.profile_items order by kind, sort_order, created_at"
        )
        items = await cur.fetchall()
    if not items:
        raise HTTPException(422, "Önce profil öğesi ekle (deneyim, beceri...).")
    lines, refs = [], {}
    for i, it in enumerate(items, 1):
        ref = f"P{i}"
        refs[ref] = str(it["id"])
        data = it["data"] or {}
        head = " @ ".join(
            str(x)
            for x in (data.get("title"), data.get("organization") or data.get("company"))
            if x
        )
        skills = f" | beceriler: {', '.join(it['skills'])}" if it["skills"] else ""
        texts = " / ".join(t for t in (it["text_tr"], it["text_en"]) if t)
        lines.append(f"{ref} [{it['kind']}] {head}{fmt_dates(it)} {texts}{skills}".rstrip())
    return "\n".join(lines), refs


_DOC_COLUMNS = (
    "id, job_id, kind::text, language::text, content, edited_content, source_map, "
    "llm_task_id, created_at, updated_at"
)


@router.post("/jobs/{job_id}/documents", status_code=status.HTTP_201_CREATED)
async def generate_document(
    job_id: UUID, body: GenerateIn, user: CurrentUser, db: UserDB
) -> TaskOut:
    cur = await db.execute("select raw_text from public.jobs where id = %s", (job_id,))
    job = await cur.fetchone()
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Bulunamadı")
    if not job[0]:
        raise HTTPException(422, "İlan metni yok")
    cur = await db.execute("select coalesce(full_name, '') from public.profiles")
    full_name = (await cur.fetchone())[0] or "(ad soyad)"

    variables = {
        "jobs_block": jobs_block([("J1", job[0])]),
        "target_language_name": LANG_NAMES[body.language],
    }
    input_: dict[str, Any] = {"job_id": str(job_id), "kind": body.kind, "language": body.language}
    if body.kind == "email":
        variables |= {
            "email_context": body.email_context,
            "days_since": str(body.days_since or 0),
            "full_name": full_name,
            "profile_block": await build_profile_block(db),
        }
    else:
        block, refs = await profile_items_block(db)
        variables["profile_items_block"] = block
        input_["item_refs"] = refs
        if body.kind == "cover_letter":
            variables |= {"tone": body.tone, "full_name": full_name}

    task = await create_task(db, user, TASK_OF[body.kind], variables, input_, job_ids=[job_id])
    await audit(db, user, f"document.{body.kind}.request", job_id)
    return task


def _check_ref(ref: str, refs: dict[str, str], problems: list[str], where: str) -> str | None:
    if ref not in refs:
        problems.append(f"{where}: '{ref}' istemde verilmiş bir profil öğesi değil")
        return None
    return refs[ref]


def cv_source_map(output: dict[str, Any], refs: dict[str, str]) -> dict[str, Any]:
    """Her CV parçası → dayandığı profile_items.id listesi. Uydurma referans → LLMOutputError."""
    problems: list[str] = []
    smap: dict[str, Any] = {}

    def sources(path: str, srcs: list[str]) -> None:
        ids = [_check_ref(r, refs, problems, path) for r in srcs]
        smap[path] = [i for i in ids if i]

    sources("headline", output["headline"]["sources"])
    sources("summary", output["summary"]["sources"])
    for i, exp in enumerate(output["experience"]):
        sources(f"experience[{i}]", [exp["item_ref"]])
        for j, bullet in enumerate(exp["bullets"]):
            sources(f"experience[{i}].bullets[{j}]", bullet["sources"])
    for i, skill in enumerate(output["skills"]):
        sources(f"skills[{i}]", skill["sources"])
    for section in ("education", "certifications", "languages", "projects"):
        for i, entry in enumerate(output[section]):
            sources(f"{section}[{i}]", [entry["item_ref"]])
    if problems:
        raise LLMOutputError(problems[:10])
    return smap


async def _store(
    db: psycopg.AsyncConnection,
    user: dict,
    task_id: UUID,
    input_: dict,
    output: dict[str, Any],
    source_map: dict[str, Any] | None,
) -> None:
    if output["language"] != input_["language"]:
        raise LLMOutputError([f"Çıktı dili '{output['language']}', istenen '{input_['language']}'"])
    cur = await db.execute(
        "insert into public.generated_documents "
        "(user_id, job_id, kind, language, content, source_map, llm_task_id) "
        "values (%s, %s, %s, %s, %s, %s, %s) returning id",
        (
            user["sub"],
            input_["job_id"],
            input_["kind"],
            output["language"],
            Jsonb(output),
            Jsonb(source_map) if source_map is not None else None,
            task_id,
        ),
    )
    await audit(db, user, f"document.{input_['kind']}.create", (await cur.fetchone())[0])


@on_complete("generate_cv")
async def _apply_cv(db, user, task_id, input_, output) -> None:
    await _store(db, user, task_id, input_, output, cv_source_map(output, input_["item_refs"]))


@on_complete("generate_cover_letter")
async def _apply_cover_letter(db, user, task_id, input_, output) -> None:
    problems: list[str] = []
    ids = [_check_ref(r, input_["item_refs"], problems, "sources") for r in output["sources"]]
    if problems:
        raise LLMOutputError(problems)
    await _store(db, user, task_id, input_, output, {"body": ids})


@on_complete("generate_email")
async def _apply_email(db, user, task_id, input_, output) -> None:
    recipient = output["suggested_recipient"]
    if recipient:
        cur = await db.execute(
            "select raw_text from public.jobs where id = %s", (input_["job_id"],)
        )
        raw = ((await cur.fetchone()) or [""])[0] or ""
        if recipient.strip().casefold() not in raw.casefold():
            raise LLMOutputError(
                [f"suggested_recipient '{recipient}' ilan metninde geçmiyor; tahmin edilemez"]
            )
    await _store(db, user, task_id, input_, output, None)


@router.get("/jobs/{job_id}/documents")
async def list_documents(job_id: UUID, db: UserDB) -> list[DocumentOut]:
    async with db.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            f"select {_DOC_COLUMNS} from public.generated_documents "  # noqa: S608
            "where job_id = %s order by created_at desc",
            (job_id,),
        )
        return [DocumentOut(**r) for r in await cur.fetchall()]


async def _get_doc(db: psycopg.AsyncConnection, doc_id: UUID) -> DocumentOut:
    async with db.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            f"select {_DOC_COLUMNS} from public.generated_documents where id = %s",  # noqa: S608
            (doc_id,),
        )
        row = await cur.fetchone()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Bulunamadı")
    return DocumentOut(**row)


@router.get("/documents/{doc_id}")
async def get_document(doc_id: UUID, db: UserDB) -> DocumentOut:
    return await _get_doc(db, doc_id)


@router.get(
    "/documents/{doc_id}/download",
    response_class=Response,
    responses={200: {"content": {DOCX_MIME: {}}, "description": "Word (DOCX) dosyası"}},
)
async def download_document(
    doc_id: UUID,
    user: CurrentUser,
    db: UserDB,
    cipher: Cipher,
    format: Literal["docx"] = "docx",  # noqa: A002 - sorgu parametresinin adı
) -> Response:
    """Belgeyi Word dosyası olarak indirir. PDF için arayüz tarayıcının yazdırma
    penceresini kullanır. İletişim bilgileri yalnızca burada, kullanıcının
    kendi isteğinde açılır; her indirme denetim kaydına yazılır."""
    doc = await _get_doc(db, doc_id)  # RLS: başkasının belgesi 404
    async with db.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            "select full_name, contact_ciphertext, contact_nonce, wrapped_dek, dek_version "
            "from public.profiles"
        )
        profile = await cur.fetchone() or {}
        await cur.execute("select company from public.jobs where id = %s", (doc.job_id,))
        job = await cur.fetchone() or {}
    contact = decrypt_contact(profile, user, cipher) if profile else None
    data = build_docx(
        doc.kind,
        doc.language,
        doc.edited_content or doc.content,
        full_name=profile.get("full_name"),
        contact=contact.model_dump(exclude_none=True) if contact else None,
    )
    await audit(db, user, "document.download", doc_id)
    name = docx_filename(doc.kind, doc.language, job.get("company"))
    return Response(
        content=data,
        media_type=DOCX_MIME,
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@router.patch("/documents/{doc_id}")
async def edit_document(
    doc_id: UUID, body: DocumentEdit, user: CurrentUser, db: UserDB
) -> DocumentOut:
    if body.edited_content is not None and len(str(body.edited_content)) > 50_000:
        raise HTTPException(422, "Düzenlenen içerik çok uzun")
    cur = await db.execute(
        "update public.generated_documents set edited_content = %s where id = %s",
        (Jsonb(body.edited_content) if body.edited_content is not None else None, doc_id),
    )
    if cur.rowcount == 0:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Bulunamadı")
    await audit(db, user, "document.edit", doc_id)
    return await _get_doc(db, doc_id)


@router.delete("/documents/{doc_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(doc_id: UUID, user: CurrentUser, db: UserDB) -> Response:
    cur = await db.execute("delete from public.generated_documents where id = %s", (doc_id,))
    if cur.rowcount == 0:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Bulunamadı")
    await audit(db, user, "document.delete", doc_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
