import httpx
import pytest
from unittest.mock import AsyncMock, patch

from api.index import app as vercel_app
from app.core.config import Settings
from app.core.database import get_db_session
from app.core.security import EncryptionService
from app.main import create_app
from app.services.hacienda_client import HaciendaAuthResponse
from app.services.token_manager import HaciendaTokenManager
from tests.conftest import build_sample_tenant


class CountingAuthClient:
    def __init__(self) -> None:
        self.auth_calls = 0

    async def authenticate(self, base_url: str, nit: str, api_password: str) -> HaciendaAuthResponse:
        self.auth_calls += 1
        return HaciendaAuthResponse(status="OK", token=f"Bearer jwt-token-{self.auth_calls}")


def test_vercel_entrypoint_exports_fastapi_app():
    assert vercel_app is not None
    assert vercel_app.title.startswith("FEL-SV")


def test_supabase_database_url_normalization():
    s1 = Settings(
        database_url="postgresql://postgres.abc:pwd@aws-0-us-east-1.pooler.supabase.com:6543/postgres"
    )
    assert s1.normalized_async_database_url.startswith("postgresql+asyncpg://")

    s2 = Settings(database_url="postgres://user:pwd@host:6543/postgres")
    assert s2.normalized_async_database_url.startswith("postgresql+asyncpg://")


@pytest.mark.asyncio
async def test_db_backed_token_cache_survives_serverless_cold_start(db_session, crypto_artifacts):
    tenant = build_sample_tenant(crypto_artifacts)
    db_session.add(tenant)
    await db_session.commit()

    enc = EncryptionService()
    client = CountingAuthClient()
    tok_mgr = HaciendaTokenManager(enc, client)
    tok_mgr._memory_cache.clear()

    # 1. Primer request: autentica contra MH y persiste token cifrado en PostgreSQL
    t1 = await tok_mgr.get_token(db_session, tenant.id)
    assert t1 == "jwt-token-1"
    assert client.auth_calls == 1

    # 2. Simular cold start en Vercel (memoria RAM vacía)
    tok_mgr._memory_cache.clear()
    t2 = await tok_mgr.get_token(db_session, tenant.id)
    assert t2 == "jwt-token-1"
    assert client.auth_calls == 1  # No llamó a Hacienda de nuevo!

    # 3. Invalidar (por ej. tras 401) debe limpiar BD y pedir nuevo token
    await tok_mgr.invalidate_token_async(db_session, tenant.id)
    t3 = await tok_mgr.get_token(db_session, tenant.id)
    assert t3 == "jwt-token-2"
    assert client.auth_calls == 2


@pytest.mark.asyncio
async def test_cron_process_endpoint_auth_and_execution(db_session):
    app = create_app()

    async def _override_db():
        yield db_session

    app.dependency_overrides[get_db_session] = _override_db
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # Sin secreto -> 401
        r_unauth = await client.post("/api/Contingency/process")
        assert r_unauth.status_code == 401

        # Con X-Cron-Secret válido (cron-job.org) -> 200
        with patch(
            "app.api.routes.contingency.process_pending_contingencies_async",
            new=AsyncMock(return_value={"events_processed": 1, "dtes_transmitted": 2, "dtes_rejected": 0}),
        ):
            r_post = await client.post(
                "/api/Contingency/process",
                headers={"X-Cron-Secret": "change-me-cron-secret"},
            )
            assert r_post.status_code == 200
            assert r_post.json()["dtes_transmitted"] == 2

            # Con Authorization: Bearer (formato oficial Vercel Cron Jobs) -> 200
            r_get = await client.get(
                "/api/Contingency/process",
                headers={"Authorization": "Bearer change-me-cron-secret"},
            )
            assert r_get.status_code == 200
            assert r_get.json()["events_processed"] == 1
