import json
import uuid
from decimal import Decimal

import pytest

from app.core.exceptions import DomainValidationError
from app.models.contingency import EventoContingencia
from app.services.dte_builder import build_full_dte_json
from app.services.geocodes import resolve_geocode
from tests.conftest import build_sample_tenant


def test_geocode_mapping_accuracy():
    assert resolve_geocode("0614") == ("06", "23", "14")
    assert resolve_geocode("1217") == ("12", "22", "17")
    assert resolve_geocode("0511") == ("05", "28", "11")


def test_build_fe_01_calculates_embedded_iva(crypto_artifacts):
    tenant = build_sample_tenant(crypto_artifacts)
    raw = json.dumps(
        {
            "identificacion": {
                "ambiente": "00",
                "tipoDte": "01",
                "numeroControl": "DTE-01-M001P001-000000000000001",
                "codigoGeneracion": str(uuid.uuid4()).upper(),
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
                    "codigo": "P1",
                    "descripcion": "Producto Test",
                    "cantidad": 1.0,
                    "uniMedida": 59,
                    "precioUni": 113.00,
                }
            ],
            "resumen": {"condicionOperacion": 1, "formaPago": "01"},
        }
    )

    built = json.loads(build_full_dte_json(raw, tenant, "012345678", "JUAN PEREZ", Decimal("113.00")))
    assert built["identificacion"]["version"] == 2
    assert built["identificacion"]["tipoModelo"] == 1
    assert built["identificacion"]["tipoOperacion"] == 1
    assert built["resumen"]["totalGravada"] == 113.00
    assert built["resumen"]["totalIva"] == 13.00
    assert built["resumen"]["totalPagar"] == 113.00


def test_build_ccf_03_separates_net_price_and_iva(crypto_artifacts):
    tenant = build_sample_tenant(crypto_artifacts)
    raw = json.dumps(
        {
            "identificacion": {
                "ambiente": "00",
                "tipoDte": "03",
                "numeroControl": "DTE-03-M001P001-000000000000001",
                "codigoGeneracion": str(uuid.uuid4()).upper(),
            },
            "receptor": {
                "nit": "06141505901018",
                "nrc": "9876543",
                "nombre": "DISTRIBUIDORA SA",
                "codActividad": "46309",
                "descActividad": "Comercio",
                "direccion": {"catMunicipio": "0511", "texto": "Santa Tecla"},
            },
            "cuerpoDocumento": [
                {"tipoItem": 1, "codigo": "C1", "descripcion": "Caja", "cantidad": 1.0, "uniMedida": 59, "precioUni": 113.00}
            ],
            "resumen": {"condicionOperacion": 2, "formaPago": "05"},
        }
    )

    built = json.loads(build_full_dte_json(raw, tenant, "06141505901018", "DISTRIBUIDORA SA", Decimal("113.00")))
    assert built["identificacion"]["version"] == 4
    assert built["receptor"]["nit"] == "06141505901018"
    assert built["resumen"]["subTotal"] == 100.00
    assert built["resumen"]["tributos"][0]["valor"] == 13.00
    assert built["resumen"]["totalPagar"] == 113.00
    assert built["resumen"]["pagos"][0]["periodo"] == 30


def test_build_ccf_without_nrc_raises(crypto_artifacts):
    tenant = build_sample_tenant(crypto_artifacts)
    raw = json.dumps(
        {
            "identificacion": {
                "ambiente": "00",
                "tipoDte": "03",
                "numeroControl": "DTE-03-M001P001-000000000000002",
                "codigoGeneracion": str(uuid.uuid4()).upper(),
            },
            "receptor": {"nit": "06141505901018", "nombre": "SIN NRC SA"},
            "cuerpoDocumento": [{"descripcion": "Item", "cantidad": 1, "precioUni": 10}],
        }
    )
    with pytest.raises(DomainValidationError, match="NRC"):
        build_full_dte_json(raw, tenant, "06141505901018", "SIN NRC SA", Decimal("10.00"))


def test_build_fse_14_applies_rete_renta(crypto_artifacts):
    tenant = build_sample_tenant(crypto_artifacts)
    raw = json.dumps(
        {
            "identificacion": {
                "ambiente": "00",
                "tipoDte": "14",
                "numeroControl": "DTE-14-M001P001-000000000000001",
                "codigoGeneracion": str(uuid.uuid4()).upper(),
            },
            "receptor": {
                "tipoDocumento": "13",
                "numDocumento": "012345678",
                "nombre": "Carlos Rivas",
                "direccion": {"catMunicipio": "0614", "texto": "San Salvador"},
            },
            "cuerpoDocumento": [{"tipoItem": 2, "descripcion": "Mantenimiento", "cantidad": 1, "precioUni": 250.00}],
            "resumen": {"condicionOperacion": 1, "formaPago": "01", "reteRenta": 25.00},
        }
    )
    built = json.loads(build_full_dte_json(raw, tenant, "012345678", "Carlos Rivas", Decimal("250.00")))
    assert built["identificacion"]["version"] == 2
    assert built["resumen"]["totalCompra"] == 250.00
    assert built["resumen"]["reteRenta"] == 25.00
    assert built["resumen"]["totalPagar"] == 225.00


def test_build_dte_under_active_contingency_sets_tipo_modelo_2(crypto_artifacts):
    tenant = build_sample_tenant(crypto_artifacts)
    contingency = EventoContingencia(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        codigo_motivo="3",
        descripcion_motivo="Caida de internet en sucursal",
        estado="Pendiente",
    )
    raw = json.dumps(
        {
            "identificacion": {
                "ambiente": "00",
                "tipoDte": "01",
                "numeroControl": "DTE-01-M001P001-000000000000009",
                "codigoGeneracion": str(uuid.uuid4()).upper(),
            },
            "receptor": {"tipoDocumento": "13", "numDocumento": "012345678", "nombre": "Cliente Offline"},
            "cuerpoDocumento": [{"descripcion": "Servicio", "cantidad": 1, "precioUni": 20.00}],
        }
    )
    built = json.loads(
        build_full_dte_json(raw, tenant, "012345678", "Cliente Offline", Decimal("20.00"), contingency)
    )
    assert built["identificacion"]["tipoModelo"] == 2
    assert built["identificacion"]["tipoOperacion"] == 2
    assert built["identificacion"]["tipoContingencia"] == 3
    assert built["identificacion"]["motivoContin"] == "Caida de internet en sucursal"
