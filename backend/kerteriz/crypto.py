"""Envelope encryption.

Katmanlar:
  * Ana anahtar (KEK): `KERTERIZ_MASTER_KEY`, yalnızca sunucuda, `.env`'de.
  * Kullanıcı veri anahtarı (DEK): her kullanıcıya rastgele 32 bayt. Veritabanında yalnızca
    KEK ile şifrelenmiş hâli durur (`profiles.wrapped_dek`, sürümü `profiles.dek_version`).
  * Veri: DEK ile AES-256-GCM. İletişim bilgileri `profiles.contact_ciphertext/contact_nonce`,
    CV dosyaları Storage'da `nonce || ciphertext` olarak.

Her şifrelemede AAD (ek doğrulanmış veri) kaydın sahibini ve yerini bağlar
(ör. `<user_id>:profiles.contact`). Böylece bir kullanıcının şifreli verisi başka
kullanıcının satırına ya da başka bir alana kopyalanırsa çözülemez.

Ana anahtar kaybolursa veri açılamaz; değiştirmek için ileride `dek_version` ile
yeniden sarma (re-wrap) yapılır, veri yeniden şifrelenmez.
"""

from __future__ import annotations

import base64
import os
from dataclasses import dataclass
from uuid import UUID

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

KEY_BYTES = 32
NONCE_BYTES = 12
DEK_VERSION = 1


class DecryptionError(Exception):
    """Veri çözülemedi: yanlış anahtar, yanlış bağlam ya da değiştirilmiş veri."""


@dataclass(frozen=True)
class Sealed:
    nonce: bytes
    ciphertext: bytes

    def to_blob(self) -> bytes:
        """Storage'a tek parça yazmak için: nonce || ciphertext."""
        return self.nonce + self.ciphertext

    @classmethod
    def from_blob(cls, blob: bytes) -> Sealed:
        if len(blob) <= NONCE_BYTES:
            raise DecryptionError("şifreli veri çok kısa")
        return cls(blob[:NONCE_BYTES], blob[NONCE_BYTES:])


def _uid(user_id: UUID | str) -> str:
    return str(UUID(str(user_id)))


def contact_aad(user_id: UUID | str) -> bytes:
    return f"{_uid(user_id)}:profiles.contact".encode()


def cv_file_aad(user_id: UUID | str, storage_path: str) -> bytes:
    return f"{_uid(user_id)}:cv_uploads:{storage_path}".encode()


def _seal(key: bytes, plaintext: bytes, aad: bytes) -> Sealed:
    nonce = os.urandom(NONCE_BYTES)  # 96 bit rastgele; anahtar başına güvenli sınırın çok altında
    return Sealed(nonce, AESGCM(key).encrypt(nonce, plaintext, aad))


def _open(key: bytes, sealed: Sealed, aad: bytes) -> bytes:
    try:
        return AESGCM(key).decrypt(sealed.nonce, sealed.ciphertext, aad)
    except InvalidTag as exc:
        raise DecryptionError("doğrulama etiketi tutmadı") from exc


class EnvelopeCipher:
    def __init__(self, master_key_b64: str) -> None:
        kek = base64.b64decode(master_key_b64, validate=True)
        if len(kek) != KEY_BYTES:
            raise ValueError("ana anahtar 32 bayt olmalı")
        self._kek = kek

    # ---- DEK yönetimi ----
    def new_wrapped_dek(self, user_id: UUID | str) -> tuple[bytes, int]:
        """Yeni kullanıcı anahtarı; veritabanına yazılacak (wrapped_dek, dek_version) döner."""
        dek = AESGCM.generate_key(bit_length=256)
        return self._wrap(dek, user_id), DEK_VERSION

    def _wrap(self, dek: bytes, user_id: UUID | str) -> bytes:
        return _seal(self._kek, dek, self._dek_aad(user_id)).to_blob()

    def unwrap_dek(self, wrapped: bytes, user_id: UUID | str, version: int) -> bytes:
        if version != DEK_VERSION:
            raise DecryptionError(f"desteklenmeyen anahtar sürümü: {version}")
        dek = _open(self._kek, Sealed.from_blob(wrapped), self._dek_aad(user_id))
        if len(dek) != KEY_BYTES:
            raise DecryptionError("veri anahtarı bozuk")
        return dek

    @staticmethod
    def _dek_aad(user_id: UUID | str) -> bytes:
        return f"{_uid(user_id)}:dek:v{DEK_VERSION}".encode()

    # ---- Veri ----
    @staticmethod
    def encrypt(dek: bytes, plaintext: bytes, aad: bytes) -> Sealed:
        return _seal(dek, plaintext, aad)

    @staticmethod
    def decrypt(dek: bytes, sealed: Sealed, aad: bytes) -> bytes:
        return _open(dek, sealed, aad)


def get_cipher() -> EnvelopeCipher:
    from kerteriz.config import get_api_settings

    return EnvelopeCipher(get_api_settings().kerteriz_master_key.get_secret_value())
