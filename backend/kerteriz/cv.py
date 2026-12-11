"""CV yükleme ve ayrıştırma (Sürüm 1, profil).

`POST /profile/cv`: dosya → metin çıkarılır → dosya kullanıcının anahtarıyla şifrelenip
Storage'a yazılır → `cv_uploads` kaydı → `parse_cv` LLM görevi açılır.
`POST /profile/cv/text`: dosyadan metin çıkmazsa (taranmış PDF) metin yapıştırma yolu.

Ayrıştırma sonucu profil TASLAĞIDIR (`llm_tasks.output`); kullanıcı formda düzeltip
kaydetmeden profile yazılmaz (contracts/schemas/parse_cv.json).
"""

from __future__ import annotations

import uuid
from typing import Annotated

import psycopg
from fastapi import APIRouter, Depends, HTTPException, UploadFile, status
from pydantic import BaseModel, ConfigDict, Field

from kerteriz.auth import CurrentToken, CurrentUser
from kerteriz.crypto import cv_file_aad
from kerteriz.cv_text import MAX_BYTES, MAX_CHARS, CVTextError, extract_text
from kerteriz.deps import Cipher, UserDB
from kerteriz.llm_tasks import TaskOut, create_task, on_complete
from kerteriz.profile import audit, user_dek
from kerteriz.storage import CVStorage, StorageError, get_storage

router = APIRouter(prefix="/profile/cv", tags=["profile"])


class CVUploadOut(BaseModel):
    cv_upload_id: uuid.UUID | None
    llm_task: TaskOut


class CVTextIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: Annotated[str, Field(min_length=20, max_length=MAX_CHARS)]


@router.post("", status_code=status.HTTP_201_CREATED)
async def upload_cv(
    file: UploadFile,
    user: CurrentUser,
    token: CurrentToken,
    db: UserDB,
    cipher: Cipher,
    storage: Annotated[CVStorage, Depends(get_storage)],
) -> CVUploadOut:
    blob = await file.read(MAX_BYTES + 1)
    try:
        kind, text = extract_text(blob)
    except CVTextError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc

    upload_id = uuid.uuid4()
    path = f"{user['sub']}/{upload_id}.bin"
    dek = await user_dek(db, user, cipher)
    sealed = cipher.encrypt(dek, blob, cv_file_aad(user["sub"], path))
    try:
        await storage.put(token, path, sealed.to_blob())
    except StorageError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Dosya depolanamadı") from exc

    # Dosya adı yalnızca gösterim için; yol hiçbir zaman kullanıcı girdisinden kurulmaz.
    filename = (file.filename or f"cv.{kind}")[:200]
    await db.execute(
        "insert into public.cv_uploads "
        "(id, user_id, storage_path, original_filename, mime_type, size_bytes) "
        "values (%s, %s, %s, %s, %s, %s)",
        (upload_id, user["sub"], path, filename, kind, len(blob)),
    )
    await audit(db, user, "cv_upload.create", upload_id)
    task = await create_task(
        db, user, "parse_cv", {"cv_text": text}, {"cv_upload_id": str(upload_id)}
    )
    return CVUploadOut(cv_upload_id=upload_id, llm_task=task)


@router.post("/text", status_code=status.HTTP_201_CREATED)
async def parse_cv_text(body: CVTextIn, user: CurrentUser, db: UserDB) -> CVUploadOut:
    task = await create_task(db, user, "parse_cv", {"cv_text": body.text.strip()}, {})
    return CVUploadOut(cv_upload_id=None, llm_task=task)


@on_complete("parse_cv")
async def _mark_parsed(
    db: psycopg.AsyncConnection, user: dict, task_id: uuid.UUID, input_: dict, output: dict
) -> None:
    # Yalnızca yüklemeyi "ayrıştırıldı" işaretler; taslak profile yazılmaz.
    if upload_id := input_.get("cv_upload_id"):
        await db.execute(
            "update public.cv_uploads set parsed_at = now() where id = %s", (upload_id,)
        )
