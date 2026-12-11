import base64
import os
import uuid

import pytest

from kerteriz.crypto import (
    DEK_VERSION,
    DecryptionError,
    EnvelopeCipher,
    Sealed,
    contact_aad,
    cv_file_aad,
)

USER_A = str(uuid.uuid4())
USER_B = str(uuid.uuid4())


def _cipher() -> EnvelopeCipher:
    return EnvelopeCipher(base64.b64encode(os.urandom(32)).decode())


def test_round_trip_contact() -> None:
    c = _cipher()
    wrapped, version = c.new_wrapped_dek(USER_A)
    dek = c.unwrap_dek(wrapped, USER_A, version)
    sealed = c.encrypt(dek, b'{"email":"a@ornek.com"}', contact_aad(USER_A))
    assert b"ornek" not in sealed.ciphertext
    assert c.decrypt(dek, sealed, contact_aad(USER_A)) == b'{"email":"a@ornek.com"}'


def test_nonce_is_fresh_each_time() -> None:
    c = _cipher()
    dek = c.unwrap_dek(*_wrapped(c, USER_A))
    a = c.encrypt(dek, b"x", contact_aad(USER_A))
    b = c.encrypt(dek, b"x", contact_aad(USER_A))
    assert a.nonce != b.nonce and a.ciphertext != b.ciphertext


def _wrapped(c: EnvelopeCipher, user: str) -> tuple[bytes, str, int]:
    wrapped, version = c.new_wrapped_dek(user)
    return wrapped, user, version


def test_ciphertext_moved_to_other_user_fails() -> None:
    c = _cipher()
    dek = c.unwrap_dek(*_wrapped(c, USER_A))
    sealed = c.encrypt(dek, b"gizli", contact_aad(USER_A))
    with pytest.raises(DecryptionError):
        c.decrypt(dek, sealed, contact_aad(USER_B))


def test_wrapped_dek_bound_to_user() -> None:
    c = _cipher()
    wrapped, version = c.new_wrapped_dek(USER_A)
    with pytest.raises(DecryptionError):
        c.unwrap_dek(wrapped, USER_B, version)


def test_wrong_master_key_fails() -> None:
    wrapped, version = _cipher().new_wrapped_dek(USER_A)
    with pytest.raises(DecryptionError):
        _cipher().unwrap_dek(wrapped, USER_A, version)


def test_tampered_data_fails() -> None:
    c = _cipher()
    dek = c.unwrap_dek(*_wrapped(c, USER_A))
    sealed = c.encrypt(dek, b"gizli", contact_aad(USER_A))
    flipped = bytes([sealed.ciphertext[0] ^ 1]) + sealed.ciphertext[1:]
    with pytest.raises(DecryptionError):
        c.decrypt(dek, Sealed(sealed.nonce, flipped), contact_aad(USER_A))


def test_cv_file_blob_round_trip_and_path_binding() -> None:
    c = _cipher()
    dek = c.unwrap_dek(*_wrapped(c, USER_A))
    path = f"{USER_A}/{uuid.uuid4()}.bin"
    blob = c.encrypt(dek, b"%PDF-1.7 ...", cv_file_aad(USER_A, path)).to_blob()
    assert c.decrypt(dek, Sealed.from_blob(blob), cv_file_aad(USER_A, path)) == b"%PDF-1.7 ..."
    with pytest.raises(DecryptionError):
        c.decrypt(dek, Sealed.from_blob(blob), cv_file_aad(USER_A, f"{USER_A}/baska.bin"))


def test_unknown_version_and_short_blob_rejected() -> None:
    c = _cipher()
    wrapped, _ = c.new_wrapped_dek(USER_A)
    with pytest.raises(DecryptionError):
        c.unwrap_dek(wrapped, USER_A, DEK_VERSION + 1)
    with pytest.raises(DecryptionError):
        Sealed.from_blob(b"kisa")


def test_invalid_master_key_and_user_id_rejected() -> None:
    with pytest.raises(ValueError):
        EnvelopeCipher(base64.b64encode(b"kisa").decode())
    with pytest.raises(ValueError):
        contact_aad("admin")
