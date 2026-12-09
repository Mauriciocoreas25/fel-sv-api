import base64
import json
import uuid
from decimal import Decimal
from unittest.mock import patch

import httpx
import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.core.exceptions import DomainValidationError
from app.main import create_app
from app.services.dte_builder import build_full_dte_json
from tests.conftest import build_sample_tenant
from tests.test_api_and_workflows import (
    FakeHaciendaClient,
    _make_test_app,
    _sample_emit_payload,
    _sample_tenant_payload,
)


ADMIN_HEADERS = {"X-Internal-Service-Secret": "change-me-internal-secret-for-django"}


@pytest.mark.asyncio
async def test_tenants_endpoints_require_admin_auth(db_session, crypto_artifacts):
    app = _make_test_app(db_session, FakeHaciendaClient())
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        assert (await client.get("/api/Tenants")).status_code == 401
        assert (
            await client.post("/api/Tenants", json=_sample_tenant_payload(crypto_artifacts))
        ).status_code == 401
        assert (
            await client.get(
                "/api/Tenants", headers={"X-Internal-Service-Secret": "wrong-secret"}
            )
        ).status_code == 401


@pytest.mark.asyncio
async def test_idor_blocked_on_dte_downloads(db_session, crypto_artifacts):
    app = _make_test_app(db_session, FakeHaciendaClient())
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        t_a = (
            await client.post(
                "/api/Tenants",
                headers=ADMIN_HEADERS,
                json=_sample_tenant_payload(crypto_artifacts, nit="06141111111015"),
            )
        ).json()["tenantId"]
        t_b = (
            await client.post(
                "/api/Tenants",
                headers=ADMIN_HEADERS,
                json=_sample_tenant_payload(crypto_artifacts, nit="06142222221015"),
            )
        ).json()["tenantId"]

        emit_a = (
            await client.post(
                "/api/Dtes/emit", headers={"X-Tenant-Id": t_a}, json=_sample_emit_payload()
            )
        ).json()
        dte_a_id = emit_a["dteId"]

        # Sin X-Tenant-Id -> 400
        assert (await client.get(f"/api/Dtes/{dte_a_id}/pdf")).status_code == 400
        # Tenant B intentando descargar DTE de Tenant A -> 404 (IDOR cerrado)
        for kind in ("pdf", "ticket", "json"):
            resp = await client.get(
                f"/api/Dtes/{dte_a_id}/{kind}", headers={"X-Tenant-Id": t_b}
            )
            assert resp.status_code == 404


@pytest.mark.asyncio
async def test_certificate_upload_rejects_oversized_and_fake_files(db_session, crypto_artifacts):
    app = _make_test_app(db_session, FakeHaciendaClient())
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # Archivo de texto arbitrario disfrazado de certificado -> 400
        fake_payload = _sample_tenant_payload(crypto_artifacts, nit="06143333331015")
        fake_payload["certificadoPfxBase64"] = base64.b64encode(b"<?php echo 'fake'; ?>").decode()
        resp_fake = await client.post("/api/Tenants", headers=ADMIN_HEADERS, json=fake_payload)
        assert resp_fake.status_code == 400

        # Archivo mayor a 256 KB -> 400
        huge_payload = _sample_tenant_payload(crypto_artifacts, nit="06144444441015")
        huge_payload["certificadoPfxBase64"] = base64.b64encode(b"A" * (300 * 1024)).decode()
        resp_huge = await client.post("/api/Tenants", headers=ADMIN_HEADERS, json=huge_payload)
        assert resp_huge.status_code == 400


def test_negative_zero_quantities_and_price_tampering_blocked(crypto_artifacts):
    tenant = build_sample_tenant(crypto_artifacts)

    def _make_raw(item: dict, tipo: str = "01", resumen: dict | None = None) -> str:
        return json.dumps(
            {
                "identificacion": {
                    "ambiente": "00",
                    "tipoDte": tipo,
                    "numeroControl": f"DTE-{tipo}-M001P001-000000000000001",
                    "codigoGeneracion": str(uuid.uuid4()).upper(),
                },
                "receptor": {
                    "tipoDocumento": "13",
                    "numDocumento": "012345678",
                    "nombre": "Cliente Test",
                    "direccion": {"catMunicipio": "0614", "texto": "San Salvador"},
                },
                "cuerpoDocumento": [item],
                "resumen": resumen or {"condicionOperacion": 1, "formaPago": "01"},
            }
        )

    # Cantidad negativa
    with pytest.raises(DomainValidationError, match="cantidad"):
        build_full_dte_json(
            _make_raw({"descripcion": "Item", "cantidad": -2, "precioUni": 10.0}),
            tenant,
            "012345678",
            "Cliente Test",
            Decimal("10.00"),
        )

    # Cantidad cero
    with pytest.raises(DomainValidationError, match="cantidad"):
        build_full_dte_json(
            _make_raw({"descripcion": "Item", "cantidad": 0, "precioUni": 10.0}),
            tenant,
            "012345678",
            "Cliente Test",
            Decimal("10.00"),
        )

    # Precio negativo
    with pytest.raises(DomainValidationError, match="precio unitario"):
        build_full_dte_json(
            _make_raw({"descripcion": "Item", "cantidad": 1, "precioUni": -5.0}),
            tenant,
            "012345678",
            "Cliente Test",
            Decimal("10.00"),
        )

    # Manipulación de ventaGravada (precio 100 pero ventaGravada 0.01)
    with pytest.raises(DomainValidationError, match="inconsistente"):
        build_full_dte_json(
            _make_raw({"descripcion": "Item", "cantidad": 1, "precioUni": 100.0, "ventaGravada": 0.01}),
            tenant,
            "012345678",
            "Cliente Test",
            Decimal("100.00"),
        )


def test_production_fail_fast_on_default_secrets_and_docs_disabled():
    with pytest.raises(ValidationError):
        Settings(environment="production")

    prod_settings = Settings(
        environment="production",
        master_encryption_key="A1B2C3D4" * 8,
        internal_service_secret="super-strong-internal-secret-value-2026",
        cron_secret="super-strong-cron-secret-value-2026",
    )
    with patch("app.main.get_settings", return_value=prod_settings):
        prod_app = create_app()
        assert prod_app.docs_url is None
        assert prod_app.redoc_url is None
        assert prod_app.openapi_url is None
