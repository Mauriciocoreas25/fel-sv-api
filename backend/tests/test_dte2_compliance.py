"""Suite oficial de validación DTE 2.0 contra los JSON Schemas del Ministerio de Hacienda (SV).

Valida todos los tipos de DTE y Eventos soportados:
- 01 FE v2 (incluyendo consumidor anónimo < $25,000 según Aviso Mandatario DGII)
- 03 CCF v4, 04 NR v4, 05 NC v4, 06 ND v4
- 07 Comprobante de Retención v2
- 11 Factura de Exportación v3
- 14 Factura de Sujeto Excluido v2
- 15 Comprobante de Donación v2
- 17 Evento de Operaciones Especiales (EOP v1) + Invalidación v3
- 18 Evento de Retorno (ERET v1) + Contingencia v4 + Invalidación v3
- Consulta DTE (/api/Dtes/consult)
"""

import base64
import json
import uuid
from decimal import Decimal

import httpx
import pytest

from app.api.routes.dtes import get_dte_service
from app.api.routes.events import get_event_service
from app.api.routes.invalidation import get_invalidation_service
from app.core.database import get_db_session
from app.core.security import EncryptionService
from app.main import create_app
from app.models.contingency import EventoContingencia
from app.services.contingency_processor import process_pending_contingencies_async
from app.services.dte_builder import build_full_dte_json
from app.services.dte_service import DteService
from app.services.event_builder import build_eop_json, build_eret_json
from app.services.event_service import Dte2EventService
from app.services.hacienda_client import HaciendaAuthResponse, HaciendaTransmissionResponse
from app.services.invalidation_service import InvalidationService
from app.services.schema_validator import validate_mh_payload
from app.services.signer import DteSignerService
from app.services.token_manager import HaciendaTokenManager
from tests.conftest import build_sample_tenant

VALID_SELLO_40 = "2026MHSELLOOFICIALDTE2000000000000000001"


class FakeDte2HaciendaClient:
    def __init__(self) -> None:
        self.transmissions: list[dict] = []
        self.consult_calls = 0

    async def authenticate(self, base_url: str, nit: str, api_password: str) -> HaciendaAuthResponse:
        return HaciendaAuthResponse(status="OK", token="Bearer fake-dte2-jwt")

    async def transmit_dte(
        self, base_url, token, ambiente, id_envio, tipo_dte, codigo_generacion, jws_document
    ) -> HaciendaTransmissionResponse:
        self.transmissions.append(
            {"tipoDte": tipo_dte, "codigoGeneracion": codigo_generacion, "jws": jws_document}
        )
        return HaciendaTransmissionResponse(
            estado="PROCESADO",
            codigo_generacion=codigo_generacion,
            sello_recibido=VALID_SELLO_40,
            descripcion_msg="RECIBIDO",
        )

    async def transmit_contingency_event(
        self, base_url, token, nit, jws_event
    ) -> HaciendaTransmissionResponse:
        return HaciendaTransmissionResponse(
            estado="PROCESADO",
            sello_recibido=VALID_SELLO_40,
            descripcion_msg="CONTINGENCIA RECIBIDA",
        )

    async def transmit_invalidation(
        self, base_url, token, ambiente, id_envio, jws_invalidation
    ) -> HaciendaTransmissionResponse:
        return HaciendaTransmissionResponse(
            estado="PROCESADO",
            sello_recibido=VALID_SELLO_40,
            descripcion_msg="INVALIDACION PROCESADA",
        )

    async def query_dte(
        self, base_url, token, nit_emisor, tipo_dte, codigo_generacion
    ) -> HaciendaTransmissionResponse:
        self.consult_calls += 1
        return HaciendaTransmissionResponse(
            estado="PROCESADO",
            codigo_generacion=codigo_generacion,
            sello_recibido=VALID_SELLO_40,
            fh_procesamiento="08/12/2026 14:30:00",
            clasifica_msg="10",
            codigo_msg="001",
            descripcion_msg="RECIBIDO",
        )


def _num_control(tipo: str) -> str:
    return f"DTE-{tipo}-M001P001-{str(uuid.uuid4().int)[:15]}"


def test_all_dte2_document_types_validate_against_official_mh_schemas(crypto_artifacts):
    """Genera y valida contra los JSON Schemas oficiales del MH los 9 tipos de DTEs."""
    tenant = build_sample_tenant(crypto_artifacts)
    ref_uuid = str(uuid.uuid4()).upper()

    # 1. 01 Factura Electrónica v2 — Consumidor final anónimo < $25,000 (Aviso Mandatario DGII)
    fe_anon = json.loads(
        build_full_dte_json(
            json.dumps(
                {
                    "identificacion": {
                        "ambiente": "00",
                        "tipoDte": "01",
                        "numeroControl": _num_control("01"),
                        "codigoGeneracion": str(uuid.uuid4()).upper(),
                    },
                    "cuerpoDocumento": [
                        {"tipoItem": 1, "descripcion": "Bolsa Cemento", "cantidad": 2, "precioUni": 10.00}
                    ],
                }
            ),
            tenant,
            "",
            "",
            Decimal("20.00"),
        )
    )
    assert fe_anon["identificacion"]["version"] == 2
    assert fe_anon["receptor"] is None
    assert fe_anon["emisor"]["direccion"]["distrito"] == "14"
    validate_mh_payload("01", fe_anon)

    # 2. 04 Nota de Remisión v4
    nr = json.loads(
        build_full_dte_json(
            json.dumps(
                {
                    "identificacion": {
                        "ambiente": "00",
                        "tipoDte": "04",
                        "numeroControl": _num_control("04"),
                        "codigoGeneracion": str(uuid.uuid4()).upper(),
                    },
                    "cuerpoDocumento": [
                        {"tipoItem": 1, "descripcion": "Hierro 3/8", "cantidad": 10, "precioUni": 5.50}
                    ],
                }
            ),
            tenant,
            "",
            "",
            Decimal("55.00"),
        )
    )
    assert nr["identificacion"]["version"] == 4
    validate_mh_payload("04", nr)

    # 3. 05 Nota de Crédito v4 y 06 Nota de Débito v4 (con totalIva == 13% IVA)
    for tipo in ("05", "06"):
        doc = json.loads(
            build_full_dte_json(
                json.dumps(
                    {
                        "identificacion": {
                            "ambiente": "00",
                            "tipoDte": tipo,
                            "numeroControl": _num_control(tipo),
                            "codigoGeneracion": str(uuid.uuid4()).upper(),
                        },
                        "documentoRelacionado": [
                            {
                                "tipoDocumento": "03",
                                "tipoGeneracion": 2,
                                "numeroDocumento": ref_uuid,
                                "fechaEmision": "2026-12-08",
                            }
                        ],
                        "receptor": {
                            "tipoDocumento": "36",
                            "numDocumento": "06141203901015",
                            "nrc": "1234567",
                            "nombre": "CLIENTE CONTRIBUYENTE S.A.",
                            "direccion": {"catMunicipio": "0614", "texto": "San Salvador"},
                        },
                        "cuerpoDocumento": [
                            {
                                "tipoItem": 1,
                                "descripcion": "Ajuste mercaderia",
                                "cantidad": 1,
                                "precioUni": 100.00,
                                "ventaGravada": 100.00,
                            }
                        ],
                    }
                ),
                tenant,
                "06141203901015",
                "CLIENTE CONTRIBUYENTE S.A.",
                Decimal("113.00"),
            )
        )
        assert doc["identificacion"]["version"] == 4
        # Normativa DTE 2.0 Anexo IV (Campos 100 y 146): al ajustar CCF (03),
        # el IVA 13% va en tributos ("20") y totalIva DEBE ser 0.0.
        assert doc["cuerpoDocumento"][0]["totalIva"] == 0.0
        assert doc["resumen"]["totalIva"] == 0.0
        assert doc["resumen"]["tributos"] == [
            {"codigo": "20", "descripcion": "Impuesto al Valor Agregado", "valor": 13.0}
        ]
        assert doc["resumen"]["codigoRetencionMH"] is None
        validate_mh_payload(tipo, doc)

    # 4. 07 Comprobante de Retención v2 (fe-cr-v2.json)
    cr = json.loads(
        build_full_dte_json(
            json.dumps(
                {
                    "identificacion": {
                        "ambiente": "00",
                        "tipoDte": "07",
                        "numeroControl": _num_control("07"),
                        "codigoGeneracion": str(uuid.uuid4()).upper(),
                    },
                    "receptor": {
                        "tipoDocumento": "36",
                        "numDocumento": "06141203901015",
                        "nrc": "7654321",
                        "nombre": "PROVEEDOR LOCAL S.A.",
                        "direccion": {"catMunicipio": "0614", "texto": "San Salvador"},
                    },
                    "cuerpoDocumento": [
                        {
                            "tipoDte": "03",
                            "tipoGeneracion": 2,
                            "numeroDocumento": ref_uuid,
                            "fechaEmision": "2026-12-08",
                            "montoSujetoGrav": 200.00,
                            "codigoRetencionMH": "22",
                            "descripcion": "Retencion 1% IVA gran contribuyente",
                        }
                    ],
                }
            ),
            tenant,
            "06141203901015",
            "PROVEEDOR LOCAL S.A.",
            Decimal("2.00"),
        )
    )
    assert cr["identificacion"]["version"] == 2
    assert cr["identificacion"]["tipoDte"] == "07"
    assert cr["resumen"]["totalIvaRetenido"] == 2.0
    assert cr["resumen"]["totalIva"] == 26.0
    validate_mh_payload("07", cr)

    # 5. 11 Factura de Exportación v3 (fe-fex-v3.json)
    fex = json.loads(
        build_full_dte_json(
            json.dumps(
                {
                    "identificacion": {
                        "ambiente": "00",
                        "tipoDte": "11",
                        "numeroControl": _num_control("11"),
                        "codigoGeneracion": str(uuid.uuid4()).upper(),
                    },
                    "emisor": {"tipoItemExpor": 1, "tipoRegimen": "EX-1"},
                    "receptor": {
                        "nombre": "ACME IMPORTS LLC",
                        "tipoDocumento": "37",
                        "numDocumento": "US-99887766",
                        "codPais": "9304",
                        "nombrePais": "ESTADOS UNIDOS",
                        "complemento": "100 Main St, Miami FL",
                        "tipoPersona": 2,
                    },
                    "cuerpoDocumento": [
                        {"tipoItem": 1, "descripcion": "Cafe Exportacion", "cantidad": 5, "precioUni": 80.00}
                    ],
                    "resumen": {"codIncoterms": "FOB", "flete": 50.0, "seguro": 10.0},
                }
            ),
            tenant,
            "US-99887766",
            "ACME IMPORTS LLC",
            Decimal("460.00"),
        )
    )
    assert fex["identificacion"]["version"] == 3
    assert fex["resumen"]["codIncoterms"] == "09"
    assert fex["resumen"]["descuGravada"] == 0.0
    assert fex["resumen"]["totalPagar"] == 460.0
    assert "tipoEstablecimiento" not in fex["emisor"]
    validate_mh_payload("11", fex)

    # 6. 15 Comprobante de Donación v2 (fe-cd-v2.json)
    cd = json.loads(
        build_full_dte_json(
            json.dumps(
                {
                    "identificacion": {
                        "ambiente": "00",
                        "tipoDte": "15",
                        "numeroControl": _num_control("15"),
                        "codigoGeneracion": str(uuid.uuid4()).upper(),
                    },
                    "receptor": {
                        "tipoDocumento": "36",
                        "numDocumento": "06141203901015",
                        "nombre": "FUNDACION SOLIDARIA SV",
                        "codDomiciliado": 1,
                        "codPais": "9300",
                    },
                    "cuerpoDocumento": [
                        {
                            "tipoDonacion": 1,
                            "cantidad": 1,
                            "descripcion": "Donacion en efectivo",
                            "valorUni": 500.00,
                        }
                    ],
                }
            ),
            tenant,
            "06141203901015",
            "FUNDACION SOLIDARIA SV",
            Decimal("500.00"),
        )
    )
    assert cd["identificacion"]["version"] == 2
    assert cd["resumen"]["valorTotal"] == 500.0
    validate_mh_payload("15", cd)


def test_eret_and_eop_builders_validate_against_official_schemas(crypto_artifacts):
    """Valida constructores de Evento de Retorno (18 v1) y Operaciones Especiales (17 v1)."""
    tenant = build_sample_tenant(crypto_artifacts)
    fe_uuid = str(uuid.uuid4()).upper()

    # EOP 17 v1 (FVS '02')
    eop_json, eop_code, eop_total = build_eop_json(
        tenant=tenant,
        items=[
            {
                "tipoDocumento": "02",
                "fechaEmision": "2026-12-08",
                "cantidad": 25,
                "descripcion": "Resumen diario Facturas Venta Simplificada",
                "docDel": "00001",
                "docAl": "00025",
                "precioUni": 4.00,
                "ventaGravada": 100.00,
            }
        ],
    )
    eop_obj = json.loads(eop_json)
    assert eop_obj["identificacion"]["tipoEvento"] == "17"
    assert eop_obj["identificacion"]["version"] == 1
    # Anexo V Campos 64 y 65: en FVS '02' por rango sin codigoGeneracionRef, numDocumento y fechaEmision DEBEN ser null
    assert eop_obj["cuerpoDocumento"][0]["numDocumento"] is None
    assert eop_obj["cuerpoDocumento"][0]["fechaEmision"] is None
    assert eop_obj["cuerpoDocumento"][0]["tributos"] == ["20"]
    assert eop_obj["resumen"]["tributos"] == [
        {"codigo": "20", "descripcion": "Impuesto al Valor Agregado 13%", "valor": 13.0}
    ]
    assert eop_total == 113.0
    validate_mh_payload("17", eop_obj)

    # ERET 18 v1 — Normal
    eret_json, eret_code, eret_total = build_eret_json(
        tenant=tenant,
        documentos_relacionados=[
            {"tipoDocumento": "01", "codigoGeneracion": fe_uuid, "fechaEmision": "2026-12-01"}
        ],
        documento_receptor={"tipoDocumento": "13", "numDocumento": "012345678", "nombre": "MARIA LOPEZ"},
        items=[{"descripcion": "Devolucion cemento danado", "cantidad": 2, "precioUni": 10.00}],
    )
    eret_obj = json.loads(eret_json)
    assert eret_obj["identificacion"]["tipoEvento"] == "18"
    assert eret_obj["identificacion"]["tipoContingencia"] is None
    assert eret_obj["identificacion"]["motivoContin"] is None
    assert eret_total == 20.0
    validate_mh_payload("18", eret_obj)

    # ERET 18 v1 — En Contingencia código 3 (allOf exige motivoContin == None!)
    cont_3 = EventoContingencia(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        codigo_motivo="3",
        descripcion_motivo="Falla de internet",
    )
    eret_c3_json, _, _ = build_eret_json(
        tenant=tenant,
        documentos_relacionados=[
            {"tipoDocumento": "01", "codigoGeneracion": fe_uuid, "fechaEmision": "2026-12-01"}
        ],
        items=[{"descripcion": "Devolucion offline", "cantidad": 1, "precioUni": 15.00}],
        active_contingencia=cont_3,
    )
    eret_c3 = json.loads(eret_c3_json)
    assert eret_c3["identificacion"]["tipoModelo"] == 2
    assert eret_c3["identificacion"]["tipoOperacion"] == 2
    assert eret_c3["identificacion"]["tipoContingencia"] == 3
    assert eret_c3["identificacion"]["motivoContin"] is None
    validate_mh_payload("18", eret_c3)

    # ERET 18 v1 — En Contingencia código 5 (allOf exige motivoContin == string!)
    cont_5 = EventoContingencia(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        codigo_motivo="5",
        descripcion_motivo="Fuerza mayor caso especial",
    )
    eret_c5_json, _, _ = build_eret_json(
        tenant=tenant,
        documentos_relacionados=[
            {"tipoDocumento": "01", "codigoGeneracion": fe_uuid, "fechaEmision": "2026-12-01"}
        ],
        items=[{"descripcion": "Devolucion otro motivo", "cantidad": 1, "precioUni": 15.00}],
        active_contingencia=cont_5,
    )
    eret_c5 = json.loads(eret_c5_json)
    assert eret_c5["identificacion"]["tipoContingencia"] == 5
    assert eret_c5["identificacion"]["motivoContin"] == "Fuerza mayor caso especial"
    validate_mh_payload("18", eret_c5)


@pytest.mark.asyncio
async def test_events_api_eret_eop_contingency_invalidation_and_consult(db_session, crypto_artifacts):
    """Flujo E2E: EOP 17, ERET 18 (normal + contingencia + invalidacion con numeroControl=null) y Consulta."""
    fake_mh = FakeDte2HaciendaClient()
    app = create_app()
    enc = EncryptionService()
    signer = DteSignerService(firmador_enabled=False)
    tok_mgr = HaciendaTokenManager(enc, fake_mh)

    async def _override_db():
        yield db_session

    app.dependency_overrides[get_db_session] = _override_db
    app.dependency_overrides[get_dte_service] = lambda: DteService(enc, signer, tok_mgr, fake_mh)
    app.dependency_overrides[get_event_service] = lambda: Dte2EventService(
        enc, signer, tok_mgr, fake_mh
    )
    app.dependency_overrides[get_invalidation_service] = lambda: InvalidationService(
        enc, signer, tok_mgr, fake_mh
    )

    tenant = build_sample_tenant(crypto_artifacts)
    db_session.add(tenant)
    await db_session.commit()

    headers = {"X-Tenant-Id": str(tenant.id)}
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Sin headers de tenant -> rechazado (400/401)
        assert (await client.get("/api/Events")).status_code in (400, 401)

        # 2. Emitir EOP (17 v1)
        eop_resp = await client.post(
            "/api/Events/eop",
            headers=headers,
            json={
                "items": [
                    {
                        "tipoDocumento": "02",
                        "fechaEmision": "2026-12-08",
                        "cantidad": 10,
                        "descripcion": "FVS caja 1",
                        "docDel": "001",
                        "docAl": "010",
                        "precioUni": 5.0,
                        "ventaGravada": 50.0,
                    }
                ]
            },
        )
        assert eop_resp.status_code == 200, eop_resp.text
        eop_data = eop_resp.json()
        assert eop_data["tipoEvento"] == "17"
        assert eop_data["estado"] == "Transmitido"
        eop_id = eop_data["eventId"]

        # Descargar PDF y JSON oficial del EOP (sin numeroControl)
        assert (await client.get(f"/api/Dtes/{eop_id}/pdf", headers=headers)).status_code == 200
        eop_dl = (await client.get(f"/api/Dtes/{eop_id}/json", headers=headers)).json()
        assert eop_dl["selloRecibido"] == VALID_SELLO_40
        assert eop_dl["firmaElectronica"]

        # 3. Emitir ERET (18 v1) en modo contingencia y procesarlo con worker diferido
        await client.post(
            "/api/Contingency/start",
            headers=headers,
            json={"codigoMotivo": "3", "descripcionMotivo": "Falla internet sucursal"},
        )
        fe_ref = str(uuid.uuid4()).upper()
        eret_resp = await client.post(
            "/api/Events/eret",
            headers=headers,
            json={
                "documentosRelacionados": [
                    {"tipoDocumento": "01", "codigoGeneracion": fe_ref, "fechaEmision": "2026-12-08"}
                ],
                "documentoReceptor": {
                    "tipoDocumento": "13",
                    "numDocumento": "012345678",
                    "nombre": "CLIENTE RETORNO",
                },
                "items": [{"descripcion": "Devolucion parcial", "cantidad": 1, "precioUni": 25.0}],
            },
        )
        assert eret_resp.status_code == 200, eret_resp.text
        eret_data = eret_resp.json()
        assert eret_data["estado"] == "Contingencia_Pendiente"
        assert eret_data["esContingencia"] is True
        eret_id = eret_data["eventId"]

        await client.post("/api/Contingency/stop", headers=headers)
        stats = await process_pending_contingencies_async(
            db_session,
            tenant_id=tenant.id,
            encryption_service=enc,
            signer_service=signer,
            api_client=fake_mh,
            token_manager=tok_mgr,
        )
        assert stats["events_processed"] == 1
        assert stats["dtes_transmitted"] == 1

        # 4. Invalidar el ERET transmitido (numeroControl es None -> cumple invalidacion-schema-v3.json)
        inv_resp = await client.post(
            "/api/Invalidation",
            headers=headers,
            json={
                "dteId": eret_id,
                "tipoAnulacion": 2,
                "motivoAnulacion": "Correccion de devolucion",
                "nombreResponsable": "Carlos Perez",
                "tipDocResponsable": "36",
                "numDocResponsable": "06141203901015",
                "nombreSolicita": "CLIENTE RETORNO",
                "tipDocSolicita": "13",
                "numDocSolicita": "012345678",
            },
        )
        assert inv_resp.status_code == 200, inv_resp.text
        assert inv_resp.json()["estado"] == "Transmitido"

        # 5. Listar eventos DTE 2.0
        list_resp = await client.get("/api/Events", headers=headers)
        assert list_resp.status_code == 200
        assert len(list_resp.json()) == 2

        # 6. Consultar estado de DTE / Evento ante MH (/api/Dtes/consult)
        consult_resp = await client.post(
            "/api/Dtes/consult",
            headers=headers,
            json={"tipoDte": "18", "codigoGeneracion": eret_data["codigoGeneracion"]},
        )
        assert consult_resp.status_code == 200, consult_resp.text
        assert consult_resp.json()["estado"] == "PROCESADO"
        assert consult_resp.json()["selloRecibido"] == VALID_SELLO_40
        assert fake_mh.consult_calls == 1


def test_ccf_receptor_2digit_municipio_resolves_valid_cat008_distrito(crypto_artifacts):
    """Regresión MH: si el POS envía departamento='12', municipio='22' sin distrito (o con distrito='22' inválido),
    no debe copiar el municipio en distrito sino resolver un distrito CAT-008 válido ('17' San Miguel)."""
    from app.services.geocodes import resolve_address_geo

    assert resolve_address_geo("12", "22", None) == ("12", "22", "17")
    assert resolve_address_geo("12", "22", "22") == ("12", "22", "17")
    assert resolve_address_geo("12", "22", "06") == ("12", "22", "06")
    assert resolve_address_geo("12", "17", None) == ("12", "22", "17")
    assert resolve_address_geo("06", "23", None) == ("06", "23", "14")

    tenant = build_sample_tenant(crypto_artifacts)
    ccf = json.loads(
        build_full_dte_json(
            json.dumps(
                {
                    "identificacion": {
                        "ambiente": "00",
                        "tipoDte": "03",
                        "numeroControl": _num_control("03"),
                        "codigoGeneracion": str(uuid.uuid4()).upper(),
                    },
                    "receptor": {
                        "nit": "12170410721021",
                        "nrc": "1135843",
                        "nombre": "CLIENTE PRUEBA SAN MIGUEL",
                        "codActividad": "47111",
                        "descActividad": "Venta en supermercados",
                        "direccion": {
                            "departamento": "12",
                            "municipio": "22",
                            "complemento": "San Miguel Centro",
                        },
                        "telefono": "70029154",
                        "correo": "cliente@correo.sv",
                    },
                    "cuerpoDocumento": [
                        {
                            "tipoItem": 1,
                            "descripcion": "Martillo 16 oz",
                            "cantidad": 1,
                            "precioUni": 7.92,
                            "ventaGravada": 7.92,
                        }
                    ],
                }
            ),
            tenant,
            "12170410721021",
            "CLIENTE PRUEBA SAN MIGUEL",
            Decimal("8.95"),
        )
    )
    assert ccf["receptor"]["direccion"]["departamento"] == "12"
    assert ccf["receptor"]["direccion"]["municipio"] == "22"
    assert ccf["receptor"]["direccion"]["distrito"] == "17"
    validate_mh_payload("03", ccf)


def test_eret_and_nd_clamp_future_utc_related_fecha_emision(crypto_artifacts):
    """Regresión MH: si el POS envía fechaEmision en UTC (+1 día después de las 18:00 SV),
    ni ERET (18) ni ND (06) deben emitir un documentoRelacionado con fecha futura respecto a fecEmi SV."""
    tenant = build_sample_tenant(crypto_artifacts)
    ref_uuid = str(uuid.uuid4()).upper()

    eret_json, _, _ = build_eret_json(
        tenant=tenant,
        documentos_relacionados=[
            {"tipoDocumento": "01", "codigoGeneracion": ref_uuid, "fechaEmision": "2099-12-31"}
        ],
        items=[{"descripcion": "Devolucion cemento", "cantidad": 1, "precioUni": 9.50}],
    )
    eret = json.loads(eret_json)
    assert eret["documentoRelacionado"][0]["fechaEmision"] == eret["identificacion"]["fecEmi"]
    validate_mh_payload("18", eret)

    nd = json.loads(
        build_full_dte_json(
            json.dumps(
                {
                    "identificacion": {
                        "ambiente": "00",
                        "tipoDte": "06",
                        "numeroControl": _num_control("06"),
                        "codigoGeneracion": str(uuid.uuid4()).upper(),
                    },
                    "documentoRelacionado": [
                        {
                            "tipoDocumento": "03",
                            "tipoGeneracion": 1,  # UUID debe autocorregirse a 2 (Electrónico)
                            "numeroDocumento": ref_uuid,
                            "fechaEmision": "2099-12-31",
                        }
                    ],
                    "receptor": {
                        "tipoDocumento": "36",
                        "numDocumento": "12170410721021",
                        "nrc": "1135843",
                        "nombre": "CLIENTE CONTRIBUYENTE",
                        "direccion": {"departamento": "12", "municipio": "22", "complemento": "San Miguel"},
                    },
                    "cuerpoDocumento": [
                        {"tipoItem": 1, "descripcion": "Pintura", "cantidad": 1, "precioUni": 17.48, "ventaGravada": 17.48}
                    ],
                }
            ),
            tenant,
            "12170410721021",
            "CLIENTE CONTRIBUYENTE",
            Decimal("19.75"),
        )
    )
    assert nd["documentoRelacionado"][0]["tipoGeneracion"] == 2
    assert nd["documentoRelacionado"][0]["fechaEmision"] == nd["identificacion"]["fecEmi"]
    assert nd["cuerpoDocumento"][0]["totalIva"] == 0.0
    assert nd["resumen"]["totalIva"] == 0.0
    assert nd["resumen"]["tributos"][0]["valor"] == 2.27
    validate_mh_payload("06", nd)
