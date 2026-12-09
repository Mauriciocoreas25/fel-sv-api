"""Pruebas del módulo de Entrega Legal al Receptor (Normativa DTE 2.0 Sección 11):
- Envío automático y manual de correo con adjuntos .json (firma+sello) y .pdf
- Bloqueo de inyección de cabeceras SMTP (\r\n)
- Enlaces públicos firmados con HMAC-SHA256 (y rechazo 403 ante tokens alterados)
- Advertencia legal en PDF/Ticket cuando ambiente == '00' (Pruebas) vs '01' (Producción)
"""

import json
import uuid
from decimal import Decimal

import fitz
import httpx
import pytest

from app.api.routes.dtes import get_delivery_service, get_dte_service
from app.core.config import Settings
from app.core.database import get_db_session
from app.core.security import EncryptionService
from app.core.timezone import utc_now
from app.main import create_app
from app.models.dte import Dte
from app.services.delivery_service import (
    DeliveryResult,
    DteDeliveryService,
    build_official_dte_json_bytes,
    generate_public_download_token,
    validate_email_address,
    verify_public_download_token,
)
from app.services.dte_builder import build_full_dte_json
from app.services.dte_service import DteService
from app.services.hacienda_client import HaciendaAuthResponse, HaciendaTransmissionResponse
from app.services.report_service import DteReportService
from app.services.signer import DteSignerService
from app.services.token_manager import HaciendaTokenManager
from tests.conftest import build_sample_tenant

VALID_SELLO_40 = "2026MHSELLOENTREGA0000000000000000000001"


class RecordingDeliveryService(DteDeliveryService):
    """Captura correos despachados (y sus adjuntos reales) sin abrir conexiones externas."""

    def __init__(self) -> None:
        cfg = Settings(
            email_enabled=True,
            email_provider="resend",
            email_from="facturacion@ferreteria.sv",
            resend_api_key="re_test_key",
            public_base_url="https://api.ferreteria.sv",
        )
        super().__init__(settings=cfg)
        self.sent_messages: list[dict] = []

    async def _dispatch(
        self, *, provider, to_email, subject, text_body, html_body, attachments
    ) -> DeliveryResult:
        self.sent_messages.append(
            {
                "provider": provider,
                "to": to_email,
                "subject": subject,
                "html": html_body,
                "attachments": [(name, mime, len(data), data) for name, mime, data in attachments],
            }
        )
        return DeliveryResult(sent=True, recipient=to_email, provider=provider, error=None)


class FakeOkHaciendaClient:
    async def authenticate(self, base_url, nit, api_password):
        return HaciendaAuthResponse(status="OK", token="Bearer fake-jwt")

    async def transmit_dte(
        self, base_url, token, ambiente, id_envio, tipo_dte, codigo_generacion, jws_document
    ):
        return HaciendaTransmissionResponse(
            estado="PROCESADO",
            codigo_generacion=codigo_generacion,
            sello_recibido=VALID_SELLO_40,
            descripcion_msg="RECIBIDO",
        )


def test_email_validation_blocks_header_injection():
    assert validate_email_address("cliente@empresa.sv") == "cliente@empresa.sv"
    assert validate_email_address("cliente@empresa.sv\r\nBcc: atacante@evil.com") is None
    assert validate_email_address("invalido-sin-arroba") is None
    assert validate_email_address("") is None


def test_hmac_public_download_token_verification():
    tid = uuid.uuid4()
    cod = str(uuid.uuid4()).upper()
    token = generate_public_download_token(tid, cod)
    assert verify_public_download_token(tid, cod, token) is True
    assert verify_public_download_token(tid, cod, token[:-1] + ("0" if token[-1] != "0" else "1")) is False
    assert verify_public_download_token(uuid.uuid4(), cod, token) is False


def test_pdf_and_ticket_include_sandbox_legal_disclaimer_only_in_test_env(crypto_artifacts):
    tenant_test = build_sample_tenant(crypto_artifacts)
    tenant_test.ambiente = "00"
    cod = str(uuid.uuid4()).upper()
    num = f"DTE-01-M001P001-{str(uuid.uuid4().int)[:15]}"
    dte_json = build_full_dte_json(
        json.dumps(
            {
                "identificacion": {
                    "ambiente": "00",
                    "tipoDte": "01",
                    "numeroControl": num,
                    "codigoGeneracion": cod,
                },
                "cuerpoDocumento": [
                    {"tipoItem": 1, "descripcion": "Martillo", "cantidad": 1, "precioUni": 12.00}
                ],
            }
        ),
        tenant_test,
        "",
        "",
        Decimal("12.00"),
    )
    dte = Dte(
        id=uuid.uuid4(),
        tenant_id=tenant_test.id,
        tipo_dte="01",
        numero_control=num,
        codigo_generacion=cod,
        fecha_emision=utc_now(),
        monto_total=Decimal("12.00"),
        receptor_documento="",
        receptor_nombre="Consumidor Final",
        estado="Transmitido",
        dte_json_original=dte_json,
        dte_jws_firmado="eyJ.fake.jws",
        sello_recepcion=VALID_SELLO_40,
        tenant=tenant_test,
    )

    # Ambiente 00 -> debe incluir advertencia legal obligatoria (Sec. 11.3 p. 25)
    pdf_test = DteReportService().generate_pdf(dte)
    doc_test = fitz.open(stream=pdf_test, filetype="pdf")
    txt_test = "\n".join(page.get_text("text") for page in doc_test)
    assert "AMBIENTE DE PRUEBAS" in txt_test
    assert "CARECE DE VALOR LEGAL" in txt_test

    # Ambiente 01 -> NO debe mostrar advertencia de pruebas
    tenant_test.ambiente = "01"
    pdf_prod = DteReportService().generate_pdf(dte)
    doc_prod = fitz.open(stream=pdf_prod, filetype="pdf")
    txt_prod = "\n".join(page.get_text("text") for page in doc_prod)
    assert "CARECE DE VALOR LEGAL" not in txt_prod


@pytest.mark.asyncio
async def test_auto_email_delivery_manual_resend_and_public_hmac_download(
    db_session, crypto_artifacts
):
    recorder = RecordingDeliveryService()
    fake_mh = FakeOkHaciendaClient()
    app = create_app()
    enc = EncryptionService()
    signer = DteSignerService(firmador_enabled=False)
    tok_mgr = HaciendaTokenManager(enc, fake_mh)

    async def _override_db():
        yield db_session

    app.dependency_overrides[get_db_session] = _override_db
    app.dependency_overrides[get_delivery_service] = lambda: recorder
    app.dependency_overrides[get_dte_service] = lambda: DteService(
        enc, signer, tok_mgr, fake_mh, delivery_service=recorder
    )

    tenant = build_sample_tenant(crypto_artifacts)
    other_tenant = build_sample_tenant(crypto_artifacts)
    other_tenant.nit = "06148888881015"
    db_session.add(tenant)
    db_session.add(other_tenant)
    await db_session.commit()

    cod = str(uuid.uuid4()).upper()
    num = f"DTE-01-M001P001-{str(uuid.uuid4().int)[:15]}"
    headers = {"X-Tenant-Id": str(tenant.id)}
    other_headers = {"X-Tenant-Id": str(other_tenant.id)}

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Emitir FE con correo -> debe enviar automáticamente JSON + PDF
        emit_resp = await client.post(
            "/api/Dtes/emit",
            headers=headers,
            json={
                "rawDteJson": json.dumps(
                    {
                        "identificacion": {
                            "ambiente": "00",
                            "tipoDte": "01",
                            "numeroControl": num,
                            "codigoGeneracion": cod,
                        },
                        "receptor": {
                            "tipoDocumento": "13",
                            "numDocumento": "012345678",
                            "nombre": "CLIENTE EMAIL",
                            "correo": "cliente@ferreteria.sv",
                        },
                        "cuerpoDocumento": [
                            {"tipoItem": 1, "descripcion": "Cemento", "cantidad": 2, "precioUni": 9.50}
                        ],
                    }
                ),
                "tipoDte": "01",
                "numeroControl": num,
                "receptorDocumento": "012345678",
                "receptorNombre": "CLIENTE EMAIL",
                "montoTotal": 19.00,
            },
        )
        assert emit_resp.status_code == 200, emit_resp.text
        data = emit_resp.json()
        assert data["emailSent"] is True
        assert data["emailDestinatario"] == "cliente@ferreteria.sv"
        assert data["publicPdfUrl"]
        assert data["publicJsonUrl"]
        assert len(recorder.sent_messages) == 1

        # Verificar que el correo incluyó exactamente 2 adjuntos: .json oficial (con firma+sello) y .pdf
        attachments = recorder.sent_messages[0]["attachments"]
        assert len(attachments) == 2
        json_att = next(a for a in attachments if a[0].endswith(".json"))
        pdf_att = next(a for a in attachments if a[0].endswith(".pdf"))
        parsed_json = json.loads(json_att[3].decode("utf-8"))
        assert parsed_json["selloRecibido"] == VALID_SELLO_40
        assert parsed_json["firmaElectronica"]
        assert pdf_att[3].startswith(b"%PDF-")

        dte_id = data["dteId"]

        # 2. Reenvío manual a otro correo + bloqueo IDOR desde otro tenant
        resend_ok = await client.post(
            f"/api/Dtes/{dte_id}/send-email",
            headers=headers,
            json={"email": "contabilidad@cliente.sv"},
        )
        assert resend_ok.status_code == 200
        assert resend_ok.json()["sent"] is True
        assert resend_ok.json()["recipient"] == "contabilidad@cliente.sv"

        resend_idor = await client.post(
            f"/api/Dtes/{dte_id}/send-email",
            headers=other_headers,
            json={"email": "hacker@evil.com"},
        )
        assert resend_idor.status_code == 404

        # 3. Obtener enlace público HMAC y descargar JSON/PDF sin autenticación
        links_resp = await client.get(f"/api/Dtes/{dte_id}/public-link", headers=headers)
        assert links_resp.status_code == 200
        token = links_resp.json()["token"]

        pub_json = await client.get(f"/public/dte/{cod}?token={token}&format=json")
        assert pub_json.status_code == 200
        assert pub_json.json()["selloRecibido"] == VALID_SELLO_40

        pub_pdf = await client.get(f"/public/dte/{cod}?token={token}&format=pdf")
        assert pub_pdf.status_code == 200
        assert pub_pdf.content.startswith(b"%PDF-")

        # 4. Token alterado -> 403 Forbidden
        tampered = await client.get(f"/public/dte/{cod}?token={'0' * 32}&format=json")
        assert tampered.status_code == 403
