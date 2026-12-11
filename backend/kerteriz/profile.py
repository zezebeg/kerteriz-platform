"""Profil API'si: profil alanları, şifreli iletişim bilgileri, profil öğeleri.

Bütün sorgular `UserDB` (RLS'li işlem) üzerinden çalışır; kullanıcı kimliği yalnızca
doğrulanmış JWT'den gelir. Başka kullanıcının satırı RLS yüzünden görünmez, bu yüzden 404 döner.
Her yazma işlemi `audit_log`'a eklenir.
"""

from __future__ import annotations

import json
from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

import psycopg
from fastapi import APIRouter, HTTPException, Response, status
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, model_validator

from kerteriz.auth import CurrentUser
from kerteriz.crypto import EnvelopeCipher, Sealed, contact_aad
from kerteriz.deps import Cipher, UserDB

router = APIRouter(prefix="/profile", tags=["profile"])

ShortText = Annotated[str, Field(max_length=300)]
LongText = Annotated[str, Field(max_length=10_000)]
RemoteType = Literal["onsite", "hybrid", "remote", "unknown"]
ItemKind = Literal["experience", "education", "skill", "certification", "language", "project"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Contact(_Strict):
    email: ShortText | None = None
    phone: Annotated[str, Field(max_length=40)] | None = None
    city: ShortText | None = None
    linkedin_url: ShortText | None = None
    github_url: ShortText | None = None
    website_url: ShortText | None = None


class ProfileUpdate(_Strict):
    full_name: ShortText | None = None
    headline_tr: ShortText | None = None
    headline_en: ShortText | None = None
    summary_tr: LongText | None = None
    summary_en: LongText | None = None
    target_roles: Annotated[list[ShortText], Field(max_length=30)] | None = None
    target_locations: Annotated[list[ShortText], Field(max_length=30)] | None = None
    remote_preference: RemoteType | None = None
    hard_constraints: dict[str, Any] | None = None


class ProfileOut(BaseModel):
    full_name: str | None
    headline_tr: str | None
    headline_en: str | None
    summary_tr: str | None
    summary_en: str | None
    target_roles: list[str]
    target_locations: list[str]
    remote_preference: RemoteType
    hard_constraints: dict[str, Any]
    contact: Contact | None
    updated_at: datetime


class ItemFields(_Strict):
    data: dict[str, Any] = {}
    text_tr: LongText | None = None
    text_en: LongText | None = None
    skills: Annotated[list[ShortText], Field(max_length=100)] = []
    start_date: date | None = None
    end_date: date | None = None
    sort_order: int = 0

    @model_validator(mode="after")
    def _dates(self):
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValueError("end_date, start_date'ten önce olamaz")
        return self


class ItemIn(ItemFields):
    kind: ItemKind


class ItemPatch(_Strict):
    kind: ItemKind | None = None
    data: dict[str, Any] | None = None
    text_tr: LongText | None = None
    text_en: LongText | None = None
    skills: Annotated[list[ShortText], Field(max_length=100)] | None = None
    start_date: date | None = None
    end_date: date | None = None
    sort_order: int | None = None


class ItemOut(ItemIn):
    model_config = ConfigDict(extra="ignore")
    id: UUID
    created_at: datetime
    updated_at: datetime


PROFILE_COLUMNS = list(ProfileUpdate.model_fields)
ITEM_COLUMNS = ["id", "kind", *ItemFields.model_fields, "created_at", "updated_at"]
NOT_FOUND = HTTPException(status.HTTP_404_NOT_FOUND, "Bulunamadı")


def _adapt(values: dict[str, Any]) -> dict[str, Any]:
    return {k: Jsonb(v) if isinstance(v, dict) else v for k, v in values.items()}


def _cols(names: list[str]) -> sql.Composable:
    return sql.SQL(", ").join(map(sql.Identifier, names))


def _set_clause(values: dict[str, Any]) -> sql.Composable:
    return sql.SQL(", ").join(
        sql.SQL("{} = {}").format(sql.Identifier(k), sql.Placeholder(k)) for k in values
    )


async def audit(db: psycopg.AsyncConnection, user: dict, action: str, entity_id=None) -> None:
    await db.execute(
        "insert into public.audit_log (user_id, actor, action, entity, entity_id) "
        "values (%s, 'user', %s, %s, %s)",
        (user["sub"], action, action.split(".")[0], entity_id),
    )


async def _fetch_one(db: psycopg.AsyncConnection, query, params=None) -> dict | None:
    async with db.cursor(row_factory=dict_row) as cur:
        await cur.execute(query, params)
        return await cur.fetchone()


# ---- Profil ----


def decrypt_contact(row: dict, user: dict, cipher: EnvelopeCipher) -> Contact | None:
    """Profil satırındaki şifreli iletişim bilgisini açar (yalnızca kullanıcının kendisi için)."""
    if row.get("contact_ciphertext") is None:
        return None
    dek = cipher.unwrap_dek(row["wrapped_dek"], user["sub"], row["dek_version"])
    sealed = Sealed(row["contact_nonce"], row["contact_ciphertext"])
    return Contact.model_validate_json(cipher.decrypt(dek, sealed, contact_aad(user["sub"])))


@router.get("")
async def get_profile(user: CurrentUser, db: UserDB, cipher: Cipher) -> ProfileOut:
    row = await _fetch_one(
        db,
        sql.SQL(
            "select {}, updated_at, contact_ciphertext, contact_nonce, wrapped_dek, dek_version "
            "from public.profiles"
        ).format(_cols(PROFILE_COLUMNS)),
    )
    if row is None:  # tetikleyici profili kayıtla birlikte oluşturur; yoksa hesap yok demektir
        raise NOT_FOUND
    contact = decrypt_contact(row, user, cipher)
    return ProfileOut(**{k: row[k] for k in [*PROFILE_COLUMNS, "updated_at"]}, contact=contact)


@router.patch("")
async def update_profile(
    body: ProfileUpdate, user: CurrentUser, db: UserDB, cipher: Cipher
) -> ProfileOut:
    values = body.model_dump(exclude_unset=True)
    for key in ("target_roles", "target_locations", "hard_constraints", "remote_preference"):
        if key in values and values[key] is None:
            raise HTTPException(422, f"{key} boş (null) olamaz")
    if values:
        await db.execute(
            sql.SQL("update public.profiles set {}").format(_set_clause(values)), _adapt(values)
        )
        await audit(db, user, "profile.update")
    return await get_profile(user, db, cipher)


async def user_dek(db: psycopg.AsyncConnection, user: dict, cipher: EnvelopeCipher) -> bytes:
    """Kullanıcının veri anahtarı; yoksa oluşturup profile yazar (satır kilitli)."""
    row = await _fetch_one(db, "select wrapped_dek, dek_version from public.profiles for update")
    if row is None:
        raise NOT_FOUND
    if row["wrapped_dek"] is None:
        wrapped, version = cipher.new_wrapped_dek(user["sub"])
        await db.execute(
            "update public.profiles set wrapped_dek = %s, dek_version = %s", (wrapped, version)
        )
    else:
        wrapped, version = row["wrapped_dek"], row["dek_version"]
    return cipher.unwrap_dek(wrapped, user["sub"], version)


@router.put("/contact", status_code=status.HTTP_204_NO_CONTENT)
async def put_contact(body: Contact, user: CurrentUser, db: UserDB, cipher: Cipher) -> Response:
    dek = await user_dek(db, user, cipher)
    plaintext = json.dumps(body.model_dump(exclude_none=True), ensure_ascii=False).encode()
    sealed = cipher.encrypt(dek, plaintext, contact_aad(user["sub"]))
    await db.execute(
        "update public.profiles set contact_ciphertext = %s, contact_nonce = %s",
        (sealed.ciphertext, sealed.nonce),
    )
    await audit(db, user, "profile.contact.update")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/contact", status_code=status.HTTP_204_NO_CONTENT)
async def delete_contact(user: CurrentUser, db: UserDB) -> Response:
    await db.execute("update public.profiles set contact_ciphertext = null, contact_nonce = null")
    await audit(db, user, "profile.contact.delete")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---- Profil öğeleri ----

_ITEM_SELECT = sql.SQL("select {} from public.profile_items").format(_cols(ITEM_COLUMNS))


@router.get("/items")
async def list_items(db: UserDB) -> list[ItemOut]:
    async with db.cursor(row_factory=dict_row) as cur:
        await cur.execute(_ITEM_SELECT + sql.SQL(" order by kind, sort_order, created_at"))
        return [ItemOut(**r) for r in await cur.fetchall()]


@router.post("/items", status_code=status.HTTP_201_CREATED)
async def create_item(body: ItemIn, user: CurrentUser, db: UserDB) -> ItemOut:
    values = {"user_id": user["sub"], **body.model_dump()}
    row = await _fetch_one(
        db,
        sql.SQL("insert into public.profile_items ({}) values ({}) returning {}").format(
            _cols(list(values)),
            sql.SQL(", ").join(map(sql.Placeholder, values)),
            _cols(ITEM_COLUMNS),
        ),
        _adapt(values),
    )
    await audit(db, user, "profile_item.create", row["id"])
    return ItemOut(**row)


@router.patch("/items/{item_id}")
async def update_item(item_id: UUID, body: ItemPatch, user: CurrentUser, db: UserDB) -> ItemOut:
    values = body.model_dump(exclude_unset=True)
    if any(values.get(k, 0) is None for k in ("kind", "data", "skills", "sort_order")):
        raise HTTPException(422, "kind, data, skills, sort_order boş (null) olamaz")
    if not values:
        row = await _fetch_one(db, _ITEM_SELECT + sql.SQL(" where id = %(id)s"), {"id": item_id})
    else:
        try:
            row = await _fetch_one(
                db,
                sql.SQL("update public.profile_items set {} where id = {} returning {}").format(
                    _set_clause(values), sql.Placeholder("_id"), _cols(ITEM_COLUMNS)
                ),
                {**_adapt(values), "_id": item_id},
            )
        except psycopg.errors.CheckViolation as exc:
            raise HTTPException(422, "end_date, start_date'ten önce olamaz") from exc
    if row is None:
        raise NOT_FOUND
    if values:
        await audit(db, user, "profile_item.update", item_id)
    return ItemOut(**row)


@router.delete("/items/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_item(item_id: UUID, user: CurrentUser, db: UserDB) -> Response:
    cur = await db.execute("delete from public.profile_items where id = %s", (item_id,))
    if cur.rowcount == 0:
        raise NOT_FOUND
    await audit(db, user, "profile_item.delete", item_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
