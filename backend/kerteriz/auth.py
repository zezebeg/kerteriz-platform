"""JWT doğrulama.

Her istekte Supabase'in verdiği erişim jetonu doğrulanır:
  * İmza, Supabase'in JWKS uç noktasındaki (`<SUPABASE_URL>/auth/v1/.well-known/jwks.json`)
    herkese açık anahtarla; anahtar jetonun `kid` başlığıyla seçilir.
  * Yalnızca asimetrik algoritmalar (ES256, RS256). `HS256` ve `none` REDDEDİLİR: aksi halde
    herkese açık anahtarı "paylaşılan sır" gibi kullanan sahte jetonlar kabul edilebilir.
  * `exp`, `aud` (= authenticated), `iss` (= <SUPABASE_URL>/auth/v1) kontrol edilir;
    `sub` geçerli bir UUID olmalıdır.
  * Bilinmeyen `kid` gelirse anahtar listesi bir kez yeniden çekilir (anahtar döndürme);
    PyJWKClient bunu 30 saniyede en fazla bir kez yapar.

İstemcinin gönderdiği kimlik bilgisine asla güvenilmez: kullanıcı kimliği yalnızca
`current_user` bağımlılığının döndürdüğü doğrulanmış taleplerden alınır.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Annotated, Any
from uuid import UUID

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from kerteriz.config import get_api_settings

ALLOWED_ALGORITHMS = frozenset({"ES256", "RS256"})
AUDIENCE = "authenticated"
LEEWAY_SECONDS = 10  # saat kayması payı


class AuthError(Exception):
    """Jeton geçersiz. Mesaj kullanıcıya gösterilmez; yalnızca günlük için."""


class AuthUnavailable(Exception):
    """Anahtar listesi alınamadı (ağ hatası): istemcinin değil sunucunun sorunu."""


class JWTVerifier:
    def __init__(self, supabase_url: str, jwks_client: jwt.PyJWKClient | None = None) -> None:
        self.issuer = f"{supabase_url.rstrip('/')}/auth/v1"
        self._jwks = jwks_client or jwt.PyJWKClient(
            f"{self.issuer}/.well-known/jwks.json", lifespan=300, timeout=5
        )

    def verify(self, token: str) -> dict[str, Any]:
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError as exc:
            raise AuthError("bozuk jeton başlığı") from exc

        alg = header.get("alg")
        kid = header.get("kid")
        if alg not in ALLOWED_ALGORITHMS:
            raise AuthError(f"izin verilmeyen algoritma: {alg!r}")
        if not isinstance(kid, str) or not kid:
            raise AuthError("kid yok")

        try:
            signing_key = self._jwks.get_signing_key(kid)
        except jwt.PyJWKClientConnectionError as exc:
            raise AuthUnavailable("JWKS alınamadı") from exc
        except jwt.PyJWKClientError as exc:
            raise AuthError("bilinmeyen kid") from exc

        # Anahtar kendi algoritmasını bildiriyorsa jetonunki onunla aynı olmalı.
        key_alg = getattr(signing_key, "algorithm_name", None)
        if key_alg and key_alg != alg:
            raise AuthError("jeton ve anahtar algoritması uyuşmuyor")

        try:
            claims = jwt.decode(
                token,
                signing_key.key,
                algorithms=[alg],
                audience=AUDIENCE,
                issuer=self.issuer,
                leeway=LEEWAY_SECONDS,
                options={"require": ["exp", "sub", "aud", "iss"]},
            )
        except jwt.PyJWTError as exc:
            raise AuthError(f"doğrulanamadı: {type(exc).__name__}") from exc

        try:
            UUID(str(claims["sub"]))
        except ValueError as exc:
            raise AuthError("sub UUID değil") from exc
        return claims


@lru_cache
def get_verifier() -> JWTVerifier:
    return JWTVerifier(get_api_settings().supabase_url)


_bearer = HTTPBearer(auto_error=False)

_UNAUTHORIZED = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Geçersiz ya da eksik oturum",
    headers={"WWW-Authenticate": "Bearer"},
)


def current_user(
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    verifier: Annotated[JWTVerifier, Depends(get_verifier)],
) -> dict[str, Any]:
    """Doğrulanmış JWT taleplerini döndürür. `user_transaction()`'a yalnızca bunlar verilir."""
    if creds is None:
        raise _UNAUTHORIZED
    try:
        return verifier.verify(creds.credentials)
    except AuthError as exc:
        raise _UNAUTHORIZED from exc
    except AuthUnavailable as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Kimlik doğrulama geçici olarak kullanılamıyor",
        ) from exc


CurrentUser = Annotated[dict[str, Any], Depends(current_user)]


def current_token(
    _verified: CurrentUser,
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> str:
    """Doğrulanmış ham jeton; yalnızca Supabase'e kullanıcı adına istek için (Storage).
    Böylece Storage'ın kendi RLS politikaları da kullanıcı kimliğiyle uygulanır."""
    assert creds is not None  # current_user zaten kontrol etti
    return creds.credentials


CurrentToken = Annotated[str, Depends(current_token)]
