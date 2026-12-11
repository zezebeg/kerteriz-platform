from fastapi.testclient import TestClient

from kerteriz.config import ApiSettings, WorkerSettings
from kerteriz.main import app


def test_health() -> None:
    r = TestClient(app).get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"
    assert r.json()["llm_provider"] == "manual"


def test_api_settings_cannot_hold_service_role_key() -> None:
    # service_role sınırı yapısal: API ayarlarında bu alan yok
    assert "supabase_service_role_key" not in ApiSettings.model_fields
    assert "supabase_service_role_key" in WorkerSettings.model_fields


def test_bad_master_key_rejected(monkeypatch) -> None:
    import base64

    import pytest

    for bad in ("<base64-32-bayt>", base64.b64encode(b"kisa").decode()):
        monkeypatch.setenv("KERTERIZ_MASTER_KEY", bad)
        with pytest.raises(ValueError):
            ApiSettings()  # type: ignore[call-arg]


def test_cors_wildcard_rejected(monkeypatch) -> None:
    monkeypatch.setenv("CORS_ORIGINS", '["*"]')
    try:
        ApiSettings()  # type: ignore[call-arg]
    except ValueError:
        return
    raise AssertionError("CORS '*' kabul edildi")
