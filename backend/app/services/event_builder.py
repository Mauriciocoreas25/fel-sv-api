"""Constructores oficiales de Eventos DTE 2.0 del Ministerio de Hacienda (SV):

- `17` Evento de Operaciones Especiales (EOP v1 — `fe-eop-v1.json`)
- `18` Evento de Retorno (ERET v1 — `fe-eret-v1.json`)
"""

from __future__ import annotations

import json
import math
import uuid
from typing import Any

from app.core.exceptions import DomainValidationError
from app.core.timezone import el_salvador_now
from app.models.contingency import EventoContingencia
from app.models.tenant import Tenant
from app.services.dte_builder import number_to_words
from app.services.schema_validator import validate_mh_payload


def build_eop_json(
    tenant: Tenant,
    items: list[dict[str, Any]],
    *,
    codigo_generacion: str | None = None,
    apendice: list[dict[str, str]] | None = None,
) -> tuple[str, str, float]:
    """Construye y valida un Evento de Operaciones Especiales (tipoEvento='17', version=1).

    Aplica según Normativa DTE 2.0 Sección 13.4 para reportar:
    - `02`: Factura de Venta Simplificada (FVS)
    - `97`: Comprobantes de Control Interno autorizados por resolución DGII

    Retorna: (json_str, codigo_generacion, total_evento)
    """
    if not items:
        raise DomainValidationError(
            "El Evento de Operaciones Especiales (EOP) requiere al menos un ítem en cuerpoDocumento."
        )

    clean_nit = (tenant.nit or "").replace("-", "").strip()
    if not clean_nit or not (tenant.nombre_emisor or "").strip():
        raise DomainValidationError("NIT y nombre del emisor son obligatorios para EOP.")

    gen_code = (codigo_generacion or str(uuid.uuid4())).upper()
    now_sv = el_salvador_now()

    cuerpo: list[dict[str, Any]] = []
    sum_no_suj = 0.0
    sum_exenta = 0.0
    sum_gravada = 0.0
    tributos_totals: dict[str, tuple[str, float]] = {}

    for idx, raw in enumerate(items, start=1):
        tipo_doc = str(raw.get("tipoDocumento") or "").strip()
        if tipo_doc not in ("02", "97"):
            raise DomainValidationError(
                f"Ítem #{idx}: tipoDocumento '{tipo_doc}' inválido para EOP (CAT-023: '02' FVS o '97' Control Interno)."
            )

        cantidad = int(raw.get("cantidad") or 1)
        if cantidad <= 0 or cantidad > 1_000_000:
            raise DomainValidationError(f"Ítem #{idx}: la cantidad debe ser un entero positivo.")

        precio_uni = round(float(raw.get("precioUni") or 0.0), 4)
        venta_no_suj = round(float(raw.get("ventaNoSuj") or 0.0), 2)
        venta_exenta = round(float(raw.get("ventaExenta") or 0.0), 2)
        venta_gravada = round(float(raw.get("ventaGravada") or 0.0), 2)

        for lbl, val in (
            ("precioUni", precio_uni),
            ("ventaNoSuj", venta_no_suj),
            ("ventaExenta", venta_exenta),
            ("ventaGravada", venta_gravada),
        ):
            if not math.isfinite(val) or val < 0 or val > 10_000_000:
                raise DomainValidationError(f"Ítem #{idx}: '{lbl}' fuera de rango permitido.")

        # Si el cliente solo informó precioUni y cantidad sin desglosar ventaGravada/Exenta/NoSuj
        if venta_no_suj == 0.0 and venta_exenta == 0.0 and venta_gravada == 0.0 and precio_uni > 0:
            venta_gravada = round(cantidad * precio_uni, 2)

        descripcion = str(raw.get("descripcion") or "").strip()
        if not descripcion:
            raise DomainValidationError(f"Ítem #{idx}: la descripción es obligatoria.")

        item_tributos = raw.get("tributos") or None
        if isinstance(item_tributos, list) and len(item_tributos) == 0:
            item_tributos = None
        # Normativa DTE 2.0 (EOP 17): si hay ventaGravada > 0, aplica IVA 13% ("20") obligatorio en ítem y resumen
        if item_tributos is None and venta_gravada > 0:
            item_tributos = ["20"]

        # Normativa DTE 2.0 Anexo V (Campos 62, 64, 65, 68, 73, 74):
        # - Campo 64 (numDocumento): DEBE ser null cuando tipoDocumento == '02' o cuando docDel/docAl están llenos.
        # - Campo 65 (fechaEmision): SOLO aplica cuando codigoGeneracionRef o numDocumento están llenos; de lo contrario DEBE ser null.
        cod_gen_ref = (
            str(raw["codigoGeneracionRef"]).upper().strip()
            if raw.get("codigoGeneracionRef")
            else None
        )
        doc_del = str(raw.get("docDel") or "").strip() or None
        doc_al = str(raw.get("docAl") or "").strip() or None
        raw_num_doc = str(raw.get("numDocumento") or "").strip() or None
        if tipo_doc == "02" or doc_del or doc_al:
            num_doc = None
        else:
            num_doc = raw_num_doc
            if num_doc:
                cantidad = 1

        if cod_gen_ref or num_doc:
            fecha_origen = str(raw.get("fechaEmision") or now_sv.strftime("%Y-%m-%d")).strip() or now_sv.strftime("%Y-%m-%d")
        else:
            fecha_origen = None

        cuerpo.append(
            {
                "numItem": idx,
                "codigoGeneracionRef": cod_gen_ref,
                "tipoDocumento": tipo_doc,
                "numDocumento": num_doc,
                "fechaEmision": fecha_origen,
                "cantidad": cantidad,
                "descripcion": descripcion[:1000],
                "docDel": doc_del,
                "docAl": doc_al,
                "precioUni": precio_uni,
                "ventaNoSuj": venta_no_suj,
                "ventaExenta": venta_exenta,
                "ventaGravada": venta_gravada,
                "tributos": item_tributos,
            }
        )

        sum_no_suj += venta_no_suj
        sum_exenta += venta_exenta
        sum_gravada += venta_gravada

        if item_tributos:
            for cod_trib in item_tributos:
                if cod_trib == "20" and venta_gravada > 0:
                    prev_desc, prev_base = tributos_totals.get(
                        "20", ("Impuesto al Valor Agregado 13%", 0.0)
                    )
                    tributos_totals["20"] = (prev_desc, round(prev_base + venta_gravada, 2))

    total_no_suj = round(sum_no_suj, 2)
    total_exenta = round(sum_exenta, 2)
    total_gravada = round(sum_gravada, 2)
    sub_total = round(total_no_suj + total_exenta + total_gravada, 2)
    resumen_tributos_list = []
    for k, (desc, base_grav) in tributos_totals.items():
        if k == "20" and base_grav > 0:
            val_iva = round(base_grav * 0.13, 2)
            if val_iva > 0:
                resumen_tributos_list.append({"codigo": k, "descripcion": desc, "valor": val_iva})
    resumen_tributos = resumen_tributos_list or None
    tributos_sum = round(sum(t["valor"] for t in (resumen_tributos or [])), 2)
    total_evento = round(sub_total + tributos_sum, 2)

    payload: dict[str, Any] = {
        "identificacion": {
            "version": 1,
            "ambiente": tenant.ambiente,
            "tipoModelo": 1,
            "tipoOperacion": 1,
            "tipoEvento": "17",
            "codigoGeneracion": gen_code,
            "fecEmi": now_sv.strftime("%Y-%m-%d"),
            "horEmi": now_sv.strftime("%H:%M:%S"),
            "tipoMoneda": "USD",
        },
        "emisor": {
            "nit": clean_nit,
            "nombre": tenant.nombre_emisor,
        },
        "cuerpoDocumento": cuerpo,
        "resumen": {
            "totalNoSuj": total_no_suj,
            "totalExenta": total_exenta,
            "totalGravada": total_gravada,
            "subTotal": sub_total,
            "tributos": resumen_tributos,
            "total": total_evento,
            "totalLetras": number_to_words(total_evento),
        },
        "apendice": apendice if apendice else None,
    }

    validate_mh_payload("17", payload)
    return json.dumps(payload, separators=(",", ":"), ensure_ascii=False), gen_code, total_evento


def build_eret_json(
    tenant: Tenant,
    documentos_relacionados: list[dict[str, Any]],
    items: list[dict[str, Any]],
    *,
    documento_receptor: dict[str, Any] | None = None,
    active_contingencia: EventoContingencia | None = None,
    codigo_generacion: str | None = None,
    fusion: str | None = None,
    recinto_fiscal: str | None = None,
    tipo_regimen: str | None = None,
    regimen: str | None = None,
    tipo_item_expor: int | None = None,
    venta_tercero: dict[str, Any] | None = None,
    compra_tercero: dict[str, Any] | None = None,
    apendice: list[dict[str, str]] | None = None,
) -> tuple[str, str, float]:
    """Construye y valida un Evento de Retorno (ERET, tipoEvento='18', version=1 — `fe-eret-v1.json`).

    Aplica según Normativa DTE 2.0 Sección 13.3 para devoluciones/reembolsos sobre:
    - `01` Factura Electrónica (FE)
    - `11` Factura de Exportación (FEX)
    - `14` Factura de Sujeto Excluido (FSE)

    Cumple estrictamente la regla `allOf` del esquema oficial:
    - Si `tipoOperacion == 1`: `tipoContingencia = null`, `motivoContin = null`.
    - Si `tipoOperacion == 2`: `tipoModelo = 2`, `tipoContingencia = 1..5`;
      `motivoContin` es string SÓLO si `tipoContingencia == 5`, de lo contrario `null`.

    Retorna: (json_str, codigo_generacion, total_pagar)
    """
    if not documentos_relacionados:
        raise DomainValidationError(
            "El Evento de Retorno (ERET) requiere al menos un documento relacionado (FE 01, FEX 11 o FSE 14)."
        )
    if not items:
        raise DomainValidationError(
            "El Evento de Retorno (ERET) requiere al menos un ítem en cuerpoDocumento."
        )
    if venta_tercero is not None and compra_tercero is not None:
        raise DomainValidationError(
            "En ERET no se pueden enviar 'ventaTercero' y 'compraTercero' simultáneamente."
        )

    clean_nit = (tenant.nit or "").replace("-", "").strip()
    if not clean_nit or not (tenant.nombre_emisor or "").strip():
        raise DomainValidationError("NIT y nombre del emisor son obligatorios para ERET.")

    # Todos los documentos relacionados deben ser de un solo tipo (Normativa 13.3.1)
    doc_types = {str(d.get("tipoDocumento") or "").strip() for d in documentos_relacionados}
    if len(doc_types) != 1:
        raise DomainValidationError(
            "Según Normativa DTE 2.0 (13.3.1), cada Evento de Retorno debe relacionarse a un solo tipo de documento."
        )
    origin_tipo_doc = next(iter(doc_types))
    if origin_tipo_doc not in ("01", "11", "14"):
        raise DomainValidationError(
            f"Tipo de documento relacionado '{origin_tipo_doc}' no permitido para ERET (solo '01' FE, '11' FEX o '14' FSE)."
        )

    gen_code = (codigo_generacion or str(uuid.uuid4())).upper()
    now_sv = el_salvador_now()
    today_sv_str = now_sv.strftime("%Y-%m-%d")

    doc_rel_formatted: list[dict[str, str]] = []
    for d in documentos_relacionados:
        cod_ref = str(d.get("codigoGeneracion") or "").upper().strip()
        fec_ref = str(d.get("fechaEmision") or "").strip()
        if not cod_ref or not fec_ref:
            raise DomainValidationError(
                "Cada documento relacionado en ERET debe incluir 'codigoGeneracion' y 'fechaEmision'."
            )
        # Protección UTC vs El Salvador (UTC-6): si el POS envía fecha UTC (+1 día después de las 18:00 SV),
        # ajustar a fecha local SV para evitar rechazo MH '[identificacion.fecEmi] FECHA NO ES CORRECTA'.
        if len(fec_ref) == 10 and fec_ref > today_sv_str:
            fec_ref = today_sv_str
        doc_rel_formatted.append(
            {
                "tipoDocumento": origin_tipo_doc,
                "codigoGeneracion": cod_ref,
                "fechaEmision": fec_ref,
            }
        )

    default_ref_codgen = doc_rel_formatted[0]["codigoGeneracion"]

    tipo_modelo = 1
    tipo_operacion = 1
    tipo_contingencia: int | None = None
    motivo_contin: str | None = None
    if active_contingencia is not None:
        tipo_modelo = 2
        tipo_operacion = 2
        try:
            tipo_contingencia = int(active_contingencia.codigo_motivo)
        except (TypeError, ValueError):
            tipo_contingencia = 2
        # Regla estricta allOf en fe-eret-v1.json: motivoContin es string SÓLO si tipoContingencia == 5
        motivo_contin = (
            (active_contingencia.descripcion_motivo or "Otro motivo de contingencia")
            if tipo_contingencia == 5
            else None
        )

    cuerpo: list[dict[str, Any]] = []
    sum_no_suj = 0.0
    sum_exenta = 0.0
    sum_gravada = 0.0
    sum_compra = 0.0
    sum_seguro = 0.0
    sum_flete = 0.0
    sum_iva_item = 0.0
    sum_iva_rete = 0.0
    sum_rete_renta = 0.0
    sum_no_gravado = 0.0

    for idx, raw in enumerate(items, start=1):
        qty = float(raw.get("cantidad") or 1.0)
        precio_uni = round(float(raw.get("precioUni") or 0.0), 4)
        monto_descu = round(float(raw.get("montoDescu") or 0.0), 2)
        if not math.isfinite(qty) or qty <= 0 or qty > 1_000_000:
            raise DomainValidationError(f"Ítem #{idx}: la cantidad debe ser mayor que 0.")
        if not math.isfinite(precio_uni) or precio_uni < 0 or precio_uni > 10_000_000:
            raise DomainValidationError(f"Ítem #{idx}: precioUni inválido.")
        if not math.isfinite(monto_descu) or monto_descu < 0:
            raise DomainValidationError(f"Ítem #{idx}: montoDescu no puede ser negativo.")

        line_net = round(max(0.0, qty * precio_uni - monto_descu), 2)
        venta_no_suj = round(float(raw.get("ventaNoSuj") or 0.0), 2)
        venta_exenta = round(float(raw.get("ventaExenta") or 0.0), 2)
        venta_gravada = round(float(raw.get("ventaGravada") or 0.0), 2)
        compra = round(float(raw.get("compra") or 0.0), 2)
        seguro = round(float(raw.get("seguro") or 0.0), 2)
        flete = round(float(raw.get("flete") or 0.0), 2)
        no_gravado = round(float(raw.get("noGravado") or 0.0), 2)
        iva_rete = round(float(raw.get("ivaRete") or 0.0), 2)
        rete_renta = round(float(raw.get("reteRenta") or 0.0), 2)

        # Autocompletar columna principal según tipo de documento origen
        if origin_tipo_doc == "14":
            if compra == 0.0 and line_net > 0:
                compra = line_net
            iva_item = 0.0
        else:
            if venta_no_suj == 0.0 and venta_exenta == 0.0 and venta_gravada == 0.0 and line_net > 0:
                venta_gravada = line_net
            iva_item = (
                round(venta_gravada * 0.13 / 1.13, 2)
                if (origin_tipo_doc == "01" and venta_gravada > 0)
                else 0.0
            )

        descripcion = str(raw.get("descripcion") or "").strip()
        if not descripcion:
            raise DomainValidationError(f"Ítem #{idx}: la descripción es obligatoria.")

        item_codgen = str(raw.get("codigoGeneracion") or default_ref_codgen).upper().strip()
        item_tributos = raw.get("tributos") or None
        if isinstance(item_tributos, list) and len(item_tributos) == 0:
            item_tributos = None

        cuerpo.append(
            {
                "numItem": idx,
                "tipoItem": int(raw.get("tipoItem") or 1),
                "codigoGeneracion": item_codgen,
                "cantidad": qty,
                "precioUni": precio_uni,
                "descripcion": descripcion[:1000],
                "codigo": str(raw.get("codigo") or f"RET-{idx}"),
                "uniMedida": int(raw.get("uniMedida") or 59),
                "montoDescu": monto_descu,
                "codTributo": raw.get("codTributo") or None,
                "ventaNoSuj": venta_no_suj,
                "ventaExenta": venta_exenta,
                "ventaGravada": venta_gravada,
                "compra": compra,
                "tributos": item_tributos,
                "psv": round(float(raw.get("psv") or 0.0), 2),
                "ivaItem": iva_item,
                "noGravado": no_gravado,
                "seguro": seguro,
                "flete": flete,
                "ivaRete": iva_rete,
                "reteRenta": rete_renta,
            }
        )

        sum_no_suj += venta_no_suj
        sum_exenta += venta_exenta
        sum_gravada += venta_gravada
        sum_compra += compra
        sum_seguro += seguro
        sum_flete += flete
        sum_iva_item += iva_item
        sum_iva_rete += iva_rete
        sum_rete_renta += rete_renta
        sum_no_gravado += no_gravado

    total_no_suj = round(sum_no_suj, 2)
    total_exenta = round(sum_exenta, 2)
    total_gravada = round(sum_gravada, 2)
    total_compra_excl = round(sum_compra, 2)
    sub_total_ventas = round(total_no_suj + total_exenta + total_gravada, 2)
    total_seguro = round(sum_seguro, 2)
    total_flete = round(sum_flete, 2)
    total_iva = round(sum_iva_item, 2)
    total_iva_rete = round(sum_iva_rete, 2)
    total_rete_renta = round(sum_rete_renta, 2)
    total_no_gravado = round(sum_no_gravado, 2)

    if origin_tipo_doc == "14":
        monto_total_op = total_compra_excl
        total_pagar = round(max(0.0, monto_total_op - total_rete_renta), 2)
    else:
        monto_total_op = round(sub_total_ventas + total_seguro + total_flete, 2)
        total_pagar = round(max(0.0, monto_total_op + total_no_gravado - total_iva_rete), 2)

    doc_block: dict[str, Any] | None = None
    if isinstance(documento_receptor, dict) and any(
        documento_receptor.get(k) for k in ("nombre", "numDocumento", "tipoDocumento", "correo")
    ):
        num_doc_clean = (
            str(documento_receptor["numDocumento"]).replace("-", "").strip()
            if documento_receptor.get("numDocumento")
            else None
        )
        doc_block = {
            "tipoDocumento": documento_receptor.get("tipoDocumento") or None,
            "numDocumento": num_doc_clean or None,
            "nombre": documento_receptor.get("nombre") or None,
            "codPais": documento_receptor.get("codPais") or None,
            "nombrePais": documento_receptor.get("nombrePais") or None,
            "telefono": documento_receptor.get("telefono") or None,
            "correo": documento_receptor.get("correo") or None,
        }

    payload: dict[str, Any] = {
        "identificacion": {
            "version": 1,
            "ambiente": tenant.ambiente,
            "tipoModelo": tipo_modelo,
            "tipoOperacion": tipo_operacion,
            "tipoEvento": "18",
            "tipoContingencia": tipo_contingencia,
            "motivoContin": motivo_contin,
            "codigoGeneracion": gen_code,
            "fecEmi": now_sv.strftime("%Y-%m-%d"),
            "horEmi": now_sv.strftime("%H:%M:%S"),
            "fusion": fusion or None,
            "tipoMoneda": "USD",
        },
        "documentoRelacionado": doc_rel_formatted,
        "emisor": {
            "nit": clean_nit,
            "nombre": tenant.nombre_emisor,
            "codEstableMH": tenant.cod_estable_mh or "M001",
            "codEstable": tenant.cod_estable_mh or "M001",
            "codPuntoVentaMH": tenant.cod_punto_venta_mh or "P001",
            "codPuntoVenta": tenant.cod_punto_venta_mh or "P001",
            "recintoFiscal": recinto_fiscal,
            "tipoRegimen": tipo_regimen,
            "regimen": regimen,
            "tipoItemExpor": tipo_item_expor,
        },
        "documento": doc_block,
        "ventaTercero": venta_tercero,
        "compraTercero": compra_tercero,
        "cuerpoDocumento": cuerpo,
        "resumen": {
            "totalNoSuj": total_no_suj,
            "totalExenta": total_exenta,
            "totalGravada": total_gravada,
            "totalCompraExcluidos": total_compra_excl,
            "subTotalVentas": sub_total_ventas,
            "tributos": None,
            "totalSeguro": total_seguro,
            "totalFlete": total_flete,
            "montoTotalOperacion": monto_total_op,
            "ivaRete": total_iva_rete,
            "reteRenta": total_rete_renta,
            "totalNoGravado": total_no_gravado,
            "totalPagar": total_pagar,
            "totalLetras": number_to_words(total_pagar),
            "totalNoOnerosas": 0.0,
            "totalIva": total_iva,
            "saldoFavor": 0.0,
        },
        "apendice": apendice if apendice else None,
    }

    validate_mh_payload("18", payload)
    return json.dumps(payload, separators=(",", ":"), ensure_ascii=False), gen_code, total_pagar
