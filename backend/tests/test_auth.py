"""JWT doğrulama testleri. İnternete çıkmaz: test anahtar çifti sahte JWKS'ten sunulur."""

from __future__ import annotations

import json
import time
import uuid

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from kerteriz.auth import AuthError, AuthUnavailable, JWTVerifier, get_verifier
from kerteriz.main import app

SUPABASE_URL = "https://test-ref.supabase.co"
ISSUER = f"{SUPABASE_URL}/auth/v1"
USER_ID = str(uuid.uuid4())


def _jwk(private_key: ec.EllipticCurvePrivateKey, kid: str) -> dict:
    jwk = json.loads(jwt.algorithms.ECAlgorithm.to_jwk(private_key.public_key()))
    return {**jwk, "kid": kid, "alg": "ES256", "use": "sig"}


class FakeJWKSClient(jwt.PyJWKClient):
    """Gerçek PyJWKClient mantığı (kid eşleme, yenileme), ağ yerine bellekten anahtar listesi."""

    def __init__(self, keys: list[dict], fail: bool = False) -> None:
        super().__init__("https://unused.invalid/jwks.json", cooldown_duration=0)
        self.keys = keys
        self.fail = fail
        self.fetches = 0

    def fetch_data(self):  # type: ignore[override]
        self.fetches += 1
        if self.fail:
            raise jwt.PyJWKClientConnectionError("ağ yok")
        return {"keys": self.keys}


@pytest.fixture
def key() -> ec.EllipticCurvePrivateKey:
    return ec.generate_private_key(ec.SECP256R1())


@pytest.fixture
def jwks(key) -> FakeJWKSClient:
    return FakeJWKSClient([_jwk(key, "kid-1")])


@pytest.fixture
def verifier(jwks) -> JWTVerifier:
    return JWTVerifier(SUPABASE_URL, jwks_client=jwks)


def make_token(key, kid="kid-1", alg="ES256", **overrides) -> str:
    now = int(time.time())
    claims = {
        "sub": USER_ID,
        "aud": "authenticated",
        "iss": ISSUER,
        "role": "authenticated",
        "iat": now,
        "exp": now + 3600,
        **overrides,
    }
    claims = {k: v for k, v in claims.items() if v is not None}
    return jwt.encode(claims, key, algorithm=alg, headers={"kid": kid})


def test_valid_token(verifier, key) -> None:
    claims = verifier.verify(make_token(key))
    assert claims["sub"] == USER_ID


def test_expired_token_rejected(verifier, key) -> None:
    with pytest.raises(AuthError):
        verifier.verify(make_token(key, exp=int(time.time()) - 60))


@pytest.mark.parametrize(
    "overrides",
    [
        {"aud": "anon"},
        {"iss": "https://baska-proje.supabase.co/auth/v1"},
        {"sub": "admin"},
        {"exp": None},
        {"sub": None},
    ],
    ids=["yanlis-aud", "yanlis-iss", "uuid-olmayan-sub", "exp-yok", "sub-yok"],
)
def test_bad_claims_rejected(verifier, key, overrides) -> None:
    with pytest.raises(AuthError):
        verifier.verify(make_token(key, **overrides))


def test_token_signed_by_other_key_rejected(verifier) -> None:
    attacker = ec.generate_private_key(ec.SECP256R1())
    with pytest.raises(AuthError):
        verifier.verify(make_token(attacker))  # aynı kid, farklı anahtar


def test_unknown_kid_rejected_after_one_refresh(verifier, jwks, key) -> None:
    with pytest.raises(AuthError):
        verifier.verify(make_token(key, kid="baska-kid"))
    assert jwks.fetches == 2  # ilk çekim + bir yenileme


def test_key_rotation_picks_up_new_key(verifier, jwks, key) -> None:
    verifier.verify(make_token(key))  # liste önbelleğe alındı
    new_key = ec.generate_private_key(ec.SECP256R1())
    jwks.keys = [*jwks.keys, _jwk(new_key, "kid-2")]
    assert verifier.verify(make_token(new_key, kid="kid-2"))["sub"] == USER_ID


def test_hs256_rejected(verifier) -> None:
    forged = make_token("x" * 32, alg="HS256")
    with pytest.raises(AuthError, match="algoritma"):
        verifier.verify(forged)


def test_alg_none_rejected(verifier) -> None:
    forged = make_token(None, alg="none")
    with pytest.raises(AuthError, match="algoritma"):
        verifier.verify(forged)


def test_missing_kid_rejected(verifier, key) -> None:
    token = jwt.encode({"sub": USER_ID}, key, algorithm="ES256")
    with pytest.raises(AuthError, match="kid"):
        verifier.verify(token)


def test_garbage_rejected(verifier) -> None:
    with pytest.raises(AuthError):
        verifier.verify("bu.bir-jeton.degil")


def test_jwks_outage_is_not_reported_as_bad_token(key) -> None:
    v = JWTVerifier(SUPABASE_URL, jwks_client=FakeJWKSClient([], fail=True))
    with pytest.raises(AuthUnavailable):
        v.verify(make_token(key))


def test_default_jwks_url() -> None:
    v = JWTVerifier(SUPABASE_URL + "/")
    assert v.issuer == ISSUER
    assert v._jwks.uri == f"{ISSUER}/.well-known/jwks.json"


# ---- HTTP katmanı ----


@pytest.fixture
def client(verifier):
    app.dependency_overrides[get_verifier] = lambda: verifier
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_me_with_valid_token(client, key) -> None:
    r = client.get("/me", headers={"Authorization": f"Bearer {make_token(key)}"})
    assert r.status_code == 200
    assert r.json() == {"user_id": USER_ID}


@pytest.mark.parametrize(
    "headers",
    [{}, {"Authorization": "Bearer bozuk"}, {"Authorization": "Basic dXNlcjpwYXNz"}],
    ids=["baslik-yok", "bozuk-jeton", "basic-sema"],
)
def test_me_rejects_without_valid_token(client, headers) -> None:
    r = client.get("/me", headers=headers)
    assert r.status_code == 401
    assert r.headers["www-authenticate"] == "Bearer"


def test_me_returns_503_when_jwks_down(key) -> None:
    down = JWTVerifier(SUPABASE_URL, jwks_client=FakeJWKSClient([], fail=True))
    app.dependency_overrides[get_verifier] = lambda: down
    try:
        r = TestClient(app).get("/me", headers={"Authorization": f"Bearer {make_token(key)}"})
    finally:
        app.dependency_overrides.clear()
    assert r.status_code == 503


def test_client_supplied_identity_is_ignored(client, key) -> None:
    other = str(uuid.uuid4())
    r = client.get(
        f"/me?user_id={other}",
        headers={"Authorization": f"Bearer {make_token(key)}", "X-User-Id": other},
    )
    assert r.json() == {"user_id": USER_ID}
