import base64
import json
import uuid

import httpx
import pytest

from app.api.routes.dtes import get_dte_service
from app.api.routes.invalidation import get_invalidation_service
from app.core.database import get_db_session
from app.core.exceptions import HaciendaUnavailableError, UnauthorizedHaciendaError
from app.core.security import EncryptionService
from app.main import create_app
from app.services.dte_service import DteService
from app.services.hacienda_client import HaciendaAuthResponse, HaciendaTransmissionResponse
from app.services.invalidation_service import InvalidationService
from app.services.signer import DteSignerService
from app.services.token_manager import HaciendaTokenManager
from app.workers.tasks import process_pending_contingencies_async


class FakeHaciendaClient:
    def __init__(self, mode: str = "ok") -> None:
        self.mode = mode
        self.dte_calls = 0
        self.event_calls = 0
        self.inv_calls = 0
        self.last_dte_jws = None

    async def authenticate(self, base_url: str, nit: str, api_password: str) -> HaciendaAuthResponse:
        return HaciendaAuthResponse(status="OK", token="Bearer fake-jwt-token")

    async def transmit_dte(
        self, base_url, token, ambiente, id_envio, tipo_dte, codigo_generacion, jws_document
    ) -> HaciendaTransmissionResponse:
        self.dte_calls += 1
        self.last_dte_jws = jws_document
        if self.mode == "unavailable":
            raise HaciendaUnavailableError("MH temporalmente caído")
        if self.mode == "401_once" and self.dte_calls == 1:
            raise UnauthorizedHaciendaError("Token expirado")
        return HaciendaTransmissionResponse(
            estado="PROCESADO",
            codigo_generacion=codigo_generacion,
            sello_recibido="2026SELLOFAKE000000000000000000000000001",
            descripcion_msg="RECIBIDO",
        )

    async def transmit_contingency_event(
        self, base_url, token, nit, jws_event
    ) -> HaciendaTransmissionResponse:
        self.event_calls += 1
        if self.mode == "already_registered":
            return HaciendaTransmissionResponse(
                estado="RECHAZADO",
                descripcion_msg="Error de validacion",
                observaciones=["Ya existe evento de contingencia para codigo generacion"],
            )
        return HaciendaTransmissionResponse(
            estado="PROCESADO",
            sello_recibido="2026SELLOCONTINGENCIA00000000000001",
            descripcion_msg="RECIBIDO",
        )

    async def transmit_invalidation(
        self, base_url, token, ambiente, id_envio, jws_invalidation
    ) -> HaciendaTransmissionResponse:
        self.inv_calls += 1
        return HaciendaTransmissionResponse(
            estado="PROCESADO",
            sello_recibido="2026SELLOANULACION0000000000000001",
            descripcion_msg="RECIBIDO",
        )


def _make_test_app(db_session, fake_client: FakeHaciendaClient):
    app = create_app()
    enc = EncryptionService()
    signer = DteSignerService(firmador_enabled=False)
    tok_mgr = HaciendaTokenManager(enc, fake_client)

    async def _override_db():
        yield db_session

    app.dependency_overrides[get_db_session] = _override_db
    app.dependency_overrides[get_dte_service] = lambda: DteService(enc, signer, tok_mgr, fake_client)
    app.dependency_overrides[get_invalidation_service] = lambda: InvalidationService(
        enc, signer, tok_mgr, fake_client
    )
    return app


def _sample_tenant_payload(crypto_artifacts: dict, nit: str = "06141203901015") -> dict:
    return {
        "nombreEmisor": "EMPRESA CLOUD S.A. DE C.V.",
        "nombreComercial": "EMPRESA CLOUD",
        "nit": nit,
        "nrc": "1234567",
        "certificadoPfxBase64": base64.b64encode(crypto_artifacts["p12_bytes"]).decode("ascii"),
        "certificadoPassword": crypto_artifacts["password"],
        "apiPassword": "ApiPasswordMH",
        "ambiente": "00",
        "canalComercial": "HYBRID",
        "nombreResponsable": "Carlos Perez",
        "tipoDocResponsable": "36",
        "numeroDocResponsable": nit,
        "tipoEstablecimiento": "01",
        "codEstableMH": "M001",
        "codPuntoVentaMH": "P001",
        "codActividad": "62010",
        "descActividad": "Programacion informatica",
        "catDepartamento": "06",
        "catMunicipio": "0614",
        "direccionTexto": "San Salvador Centro",
        "telefono": "22223333",
        "correo": "emisor@cloud.sv",
    }


def _sample_emit_payload() -> dict:
    cod_gen = str(uuid.uuid4()).upper()
    num_ctrl = f"DTE-01-M001P001-{str(uuid.uuid4().int)[:15]}"
    raw = {
        "identificacion": {
            "ambiente": "00",
            "tipoDte": "01",
            "numeroControl": num_ctrl,
            "codigoGeneracion": cod_gen,
        },
        "receptor": {
            "tipoDocumento": "13",
            "numDocumento": "012345678",
            "nombre": "JUAN PEREZ",
            "direccion": {"catMunicipio": "0614", "texto": "San Salvador"},
        },
        "cuerpoDocumento": [
            {
                "tipoItem": 1,
                "codigo": "PROD-1",
                "descripcion": "Suscripcion FEL Cloud",
                "cantidad": 1.0,
                "uniMedida": 59,
                "precioUni": 50.00,
            }
        ],
        "resumen": {"condicionOperacion": 1, "formaPago": "01"},
    }
    return {
        "rawDteJson": json.dumps(raw),
        "tipoDte": "01",
        "numeroControl": num_ctrl,
        "receptorDocumento": "012345678",
        "receptorNombre": "JUAN PEREZ",
        "montoTotal": 50.00,
    }


@pytest.mark.asyncio
async def test_full_lifecycle_tenant_emit_reports_invalidation(db_session, crypto_artifacts):
    fake_mh = FakeHaciendaClient(mode="401_once")
    app = _make_test_app(db_session, fake_mh)

    transport = httpx.ASGITransport(app=app)
    admin_headers = {"X-Internal-Service-Secret": "change-me-internal-secret-for-django"}
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Healthcheck y verificación de que debug-cert fue eliminado
        assert (await client.get("/health")).status_code == 200
        assert (await client.get("/api/Tenants/debug-cert", headers=admin_headers)).status_code in (404, 422)

        # 2. Registrar Tenant y rotar API Key B2B (requiere autenticación administrativa)
        t_resp = await client.post(
            "/api/Tenants", headers=admin_headers, json=_sample_tenant_payload(crypto_artifacts)
        )
        assert t_resp.status_code == 200
        tenant_id = t_resp.json()["tenantId"]

        key_resp = await client.post(f"/api/Tenants/{tenant_id}/api-key", headers=admin_headers)
        assert key_resp.status_code == 200
        assert key_resp.json()["apiKey"].startswith("felsv_live_")

        headers = {"X-Tenant-Id": tenant_id}

        # 3. Emitir DTE (prueba reintento automático 401 -> éxito PROCESADO)
        emit_resp = await client.post("/api/Dtes/emit", headers=headers, json=_sample_emit_payload())
        assert emit_resp.status_code == 200
        emit_data = emit_resp.json()
        assert emit_data["estado"] == "Transmitido"
        assert emit_data["selloRecepcion"] == "2026SELLOFAKE000000000000000000000000001"
        assert fake_mh.dte_calls == 2
        dte_id = emit_data["dteId"]

        # 4. Descargar PDF A4, Ticket 80mm y JSON firmado (exige X-Tenant-Id propietario)
        pdf_resp = await client.get(f"/api/Dtes/{dte_id}/pdf", headers=headers)
        assert pdf_resp.status_code == 200
        assert pdf_resp.content.startswith(b"%PDF-")

        ticket_resp = await client.get(f"/api/Dtes/{dte_id}/ticket", headers=headers)
        assert ticket_resp.status_code == 200
        assert ticket_resp.content.startswith(b"%PDF-")

        json_resp = await client.get(f"/api/Dtes/{dte_id}/json", headers=headers)
        assert json_resp.status_code == 200
        downloaded = json_resp.json()
        assert downloaded["selloRecibido"] == "2026SELLOFAKE000000000000000000000000001"
        assert downloaded["firmaElectronica"]

        # 5. Invalidar DTE transmitido
        inv_resp = await client.post(
            "/api/Invalidation",
            headers=headers,
            json={
                "dteId": dte_id,
                "tipoAnulacion": 2,
                "motivoAnulacion": "Cliente solicito cambio en los datos de facturacion",
                "nombreResponsable": "Carlos Perez",
                "tipDocResponsable": "36",
                "numDocResponsable": "06141203901015",
                "nombreSolicita": "JUAN PEREZ",
                "tipDocSolicita": "13",
                "numDocSolicita": "012345678",
            },
        )
        assert inv_resp.status_code == 200
        assert inv_resp.json()["estado"] == "Transmitido"
        assert inv_resp.json()["selloRecepcion"] == "2026SELLOANULACION0000000000000001"

        # 6. Re-invalidar debe ser rechazado (400)
        inv_again = await client.post(
            "/api/Invalidation",
            headers=headers,
            json={
                "dteId": dte_id,
                "tipoAnulacion": 2,
                "motivoAnulacion": "Intento duplicado de invalidacion",
                "nombreResponsable": "Carlos Perez",
                "tipDocResponsable": "36",
                "numDocResponsable": "06141203901015",
                "nombreSolicita": "JUAN PEREZ",
                "tipDocSolicita": "13",
                "numDocSolicita": "012345678",
            },
        )
        assert inv_again.status_code == 400


@pytest.mark.asyncio
async def test_hacienda_503_and_contingency_worker_batch_transmission(db_session, crypto_artifacts):
    fake_mh = FakeHaciendaClient(mode="unavailable")
    app = _make_test_app(db_session, fake_mh)
    transport = httpx.ASGITransport(app=app)

    admin_headers = {"X-Internal-Service-Secret": "change-me-internal-secret-for-django"}
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        t_resp = await client.post(
            "/api/Tenants",
            headers=admin_headers,
            json=_sample_tenant_payload(crypto_artifacts, nit="06149999991015"),
        )
        tenant_id = t_resp.json()["tenantId"]
        headers = {"X-Tenant-Id": tenant_id}

        # 1. Emisión cuando MH está caído retorna 503 HACIENDA_UNAVAILABLE
        r503 = await client.post("/api/Dtes/emit", headers=headers, json=_sample_emit_payload())
        assert r503.status_code == 503
        assert r503.json()["errorCode"] == "HACIENDA_UNAVAILABLE"

        # 2. Abrir contingencia -> emitir DTE diferido -> cerrar contingencia
        st = await client.post(
            "/api/Contingency/start",
            headers=headers,
            json={"codigoMotivo": "3", "descripcionMotivo": "Falla de internet sucursal"},
        )
        assert st.status_code == 200

        deferred = await client.post("/api/Dtes/emit", headers=headers, json=_sample_emit_payload())
        assert deferred.status_code == 200
        assert deferred.json()["estado"] == "Contingencia_Pendiente"
        assert deferred.json()["esContingencia"] is True

        stop = await client.post("/api/Contingency/stop", headers=headers)
        assert stop.status_code == 200

        # 3. Ejecutar el procesador de contingencias (simulando MH recuperado con idempotencia)
        fake_mh.mode = "already_registered"
        enc = EncryptionService()
        signer = DteSignerService(firmador_enabled=False)
        tok_mgr = HaciendaTokenManager(enc, fake_mh)

        stats = await process_pending_contingencies_async(
            db_session,
            encryption_service=enc,
            signer_service=signer,
            api_client=fake_mh,
            token_manager=tok_mgr,
        )
        assert stats["events_processed"] == 1
        assert stats["dtes_transmitted"] == 1

        # Verificar que el DTE pasó a Transmitido
        dtes_resp = await client.get("/api/Dtes", headers=headers)
        statuses = [d["estado"] for d in dtes_resp.json()]
        assert "Transmitido" in statuses
