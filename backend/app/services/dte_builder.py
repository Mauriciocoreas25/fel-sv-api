import json
import math
import re
from decimal import Decimal
from typing import Any

from app.core.exceptions import DomainValidationError
from app.core.timezone import el_salvador_now
from app.models.contingency import EventoContingencia
from app.models.tenant import Tenant
from app.services.geocodes import resolve_address_geo, resolve_geocode
from app.services.schema_validator import validate_mh_payload

# Versiones oficiales según Normativa DTE 2.0 y svfe-json-schemas del MH (SV)
DTE_VERSIONS: dict[str, int] = {
    "01": 2,  # Factura Electrónica v2
    "03": 4,  # Comprobante de Crédito Fiscal v4
    "04": 4,  # Nota de Remisión v4
    "05": 4,  # Nota de Crédito v4
    "06": 4,  # Nota de Débito v4
    "07": 2,  # Comprobante de Retención v2
    "08": 2,  # Comprobante de Liquidación v2
    "09": 2,  # Documento Contable de Liquidación v2
    "11": 3,  # Factura de Exportación v3
    "14": 2,  # Factura de Sujeto Excluido v2
    "15": 2,  # Comprobante de Donación v2
    "17": 1,  # Evento de Operaciones Especiales (EOP) v1
    "18": 1,  # Evento de Retorno (ERET) v1
}

# Mapeo rápido de abreviaturas legadas a CAT-031 (INCOTERMS de 2 dígitos)
INCOTERMS_LEGACY_MAP: dict[str, tuple[str, str]] = {
    "EXW": ("01", "EXW-En fabrica"),
    "FCA": ("02", "FCA-Libre transportista"),
    "CPT": ("03", "CPT-Transporte pagado hasta"),
    "CIP": ("04", "CIP-Transporte y seguro pagado hasta"),
    "DAP": ("05", "DAP-Entrega en el lugar"),
    "DPU": ("06", "DPU-Entregado en el lugar descargado"),
    "DDP": ("07", "DDP-Entrega con impuestos pagados"),
    "FAS": ("08", "FAS-Libre al costado del buque"),
    "FOB": ("09", "FOB-Libre a bordo"),
    "CFR": ("10", "CFR-Costo y flete"),
    "CIF": ("11", "CIF- Costo seguro y flete"),
}


def number_to_words(amount: float) -> str:
    return f"SON {amount:.2f} DOLARES DE LOS ESTADOS UNIDOS DE AMERICA"


def _clean_digits(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.replace("-", "").strip()
    return cleaned or None


def resolve_tenant_geo(tenant: Tenant) -> tuple[str, str, str]:
    """Resuelve (departamento, municipio, distrito) conforme a CAT-012, CAT-013 y CAT-008."""
    return resolve_address_geo(
        dept=tenant.cat_departamento,
        muni=tenant.cat_municipio,
        dist=tenant.cat_distrito,
        fallback=("12", "22", "17"),
    )


def _validate_tenant_emisor(tenant: Tenant) -> None:
    if not (tenant.nombre_emisor or "").strip():
        raise DomainValidationError(
            "El nombre del emisor (Razón Social) es obligatorio y no puede estar vacío."
        )
    if not (tenant.nit or "").strip():
        raise DomainValidationError("El NIT del emisor es obligatorio y no puede estar vacío.")
    if not (tenant.cod_actividad or "").strip():
        raise DomainValidationError(
            "El código de actividad económica del emisor es obligatorio y no puede estar vacío."
        )
    if not (tenant.desc_actividad or "").strip():
        raise DomainValidationError(
            "La descripción de la actividad del emisor es obligatoria y no puede estar vacía."
        )
    if not tenant.cat_departamento or not re.match(r"^\d{2}$", tenant.cat_departamento):
        raise DomainValidationError(
            "El departamento del emisor es obligatorio y debe tener un código de 2 dígitos (CAT-012)."
        )
    if not tenant.cat_municipio or not re.match(r"^\d{2,4}$", tenant.cat_municipio):
        raise DomainValidationError(
            "El municipio del emisor es obligatorio y debe tener un código numérico de 2 a 4 dígitos (CAT-013)."
        )
    if not (tenant.direccion_texto or "").strip():
        raise DomainValidationError(
            "La dirección del emisor es obligatoria y no puede estar vacía."
        )
    if not (tenant.telefono or "").strip():
        raise DomainValidationError(
            "El teléfono del emisor es obligatorio y no puede estar vacío."
        )
    if not (tenant.correo or "").strip():
        raise DomainValidationError(
            "El correo electrónico del emisor es obligatorio y no puede estar vacío."
        )


def build_full_dte_json(
    raw_dte_json: str,
    tenant: Tenant,
    receptor_documento: str,
    receptor_nombre: str,
    monto_total: Decimal,
    active_contingencia: EventoContingencia | None = None,
) -> str:
    """Construye y valida el JSON completo conforme a la Normativa DTE 2.0 del MH (El Salvador).

    Soporta:
    - 01 Factura Electrónica (v2) — incluye soporte Aviso Mandatario DGII (< $25,000 sin doc/correo)
    - 03 Comprobante de Crédito Fiscal (v4)
    - 04 Nota de Remisión (v4)
    - 05 Nota de Crédito (v4)
    - 06 Nota de Débito (v4)
    - 07 Comprobante de Retención (v2)
    - 11 Factura de Exportación (v3)
    - 14 Factura Sujeto Excluido (v2)
    - 15 Comprobante de Donación (v2)
    """
    _validate_tenant_emisor(tenant)

    try:
        root: dict[str, Any] = json.loads(raw_dte_json)
    except json.JSONDecodeError as exc:
        raise DomainValidationError(f"JSON de entrada inválido: {exc}") from exc

    identificacion = root.get("identificacion")
    if not isinstance(identificacion, dict):
        raise DomainValidationError("El bloque 'identificacion' es obligatorio en rawDteJson.")

    tipo_dte = str(identificacion.get("tipoDte") or "01")
    raw_version = int(identificacion.get("version") or DTE_VERSIONS.get(tipo_dte, 1))
    version = DTE_VERSIONS.get(tipo_dte, raw_version)
    ambiente = str(identificacion.get("ambiente") or tenant.ambiente or "00")
    numero_control = str(identificacion.get("numeroControl") or "")
    codigo_generacion = str(identificacion.get("codigoGeneracion") or "").upper()

    now_sv = el_salvador_now()

    tipo_contingencia: int | None = None
    motivo_contin: str | None = None
    if active_contingencia is not None and tipo_dte != "15":
        try:
            tipo_contingencia = int(active_contingencia.codigo_motivo)
        except (TypeError, ValueError):
            tipo_contingencia = None
        motivo_contin = active_contingencia.descripcion_motivo

    dte_obj: dict[str, Any] = {}

    # 1. Identificación
    if tipo_dte == "15":
        # Comprobante de Donación (fe-cd-v2.json): sin tipoContingencia/motivoContin, tipoOperacion=1
        ident_obj: dict[str, Any] = {
            "version": version,
            "ambiente": ambiente,
            "tipoDte": tipo_dte,
            "numeroControl": numero_control,
            "codigoGeneracion": codigo_generacion,
            "tipoModelo": 1,
            "tipoOperacion": 1,
            "fecEmi": now_sv.strftime("%Y-%m-%d"),
            "horEmi": now_sv.strftime("%H:%M:%S"),
            "tipoMoneda": "USD",
        }
    else:
        ident_obj = {
            "version": version,
            "ambiente": ambiente,
            "tipoDte": tipo_dte,
            "numeroControl": numero_control,
            "codigoGeneracion": codigo_generacion,
            "tipoModelo": 2 if active_contingencia is not None else 1,
            "tipoOperacion": 2 if active_contingencia is not None else 1,
            "tipoContingencia": tipo_contingencia,
            "motivoContin": motivo_contin,
            "fecEmi": now_sv.strftime("%Y-%m-%d"),
            "horEmi": now_sv.strftime("%H:%M:%S"),
            "tipoMoneda": "USD",
        }
        if tipo_dte in ("05", "06", "07"):
            ident_obj["fusion"] = identificacion.get("fusion")
    dte_obj["identificacion"] = ident_obj

    # 2. Documento Relacionado (en DTE 2.0 aplica para 01, 03, 04, 05, 06 y 11 FEX v3)
    raw_doc_rel = root.get("documentoRelacionado")
    related_doc_num: str | None = None
    related_doc_tipo: str | None = None
    today_sv_str = now_sv.strftime("%Y-%m-%d")
    uuid_pattern = re.compile(r"^[A-F0-9]{8}-[A-F0-9]{4}-[A-F0-9]{4}-[A-F0-9]{4}-[A-F0-9]{12}$")
    if tipo_dte not in ("07", "14", "15"):
        if isinstance(raw_doc_rel, list) and len(raw_doc_rel) > 0:
            doc_rel_list = []
            for item in raw_doc_rel:
                r_num_doc = str(item.get("numeroDocumento") or "").strip()
                r_tipo_gen = item.get("tipoGeneracion")
                if r_tipo_gen is None:
                    r_tipo_gen = item.get("tipoDocRelacionado", 1)
                # Si numeroDocumento es UUID v4 (36 chars), en MH siempre corresponde a tipoGeneracion=2 (Electrónico)
                if uuid_pattern.match(r_num_doc.upper()):
                    r_num_doc = r_num_doc.upper()
                    r_tipo_gen = 2
                r_fecha = str(item.get("fechaEmision") or item.get("fechaGeneracion") or today_sv_str).strip()
                # Protección UTC vs El Salvador (UTC-6): un documento relacionado nunca puede tener fecha futura
                if re.match(r"^\d{4}-\d{2}-\d{2}$", r_fecha) and r_fecha > today_sv_str:
                    r_fecha = today_sv_str
                doc_rel_list.append(
                    {
                        "tipoDocumento": item.get("tipoDocumento"),
                        "tipoGeneracion": int(r_tipo_gen),
                        "numeroDocumento": r_num_doc,
                        "fechaEmision": r_fecha,
                    }
                )
            dte_obj["documentoRelacionado"] = doc_rel_list
            related_doc_num = doc_rel_list[0].get("numeroDocumento")
            related_doc_tipo = str(doc_rel_list[0].get("tipoDocumento") or "").strip() or None
        else:
            dte_obj["documentoRelacionado"] = None

    # 3. Emisor (autocompletado desde el Tenant conforme a DTE 2.0)
    clean_nit = (tenant.nit or "").replace("-", "").strip()
    clean_nrc = (tenant.nrc or "").replace("-", "").strip()
    dept_code, muni_code, dist_code = resolve_tenant_geo(tenant)

    if tipo_dte == "15":
        # Comprobante de Donación (fe-cd-v2.json): usa tipoDocumento y numDocumento en emisor
        emisor_dict: dict[str, Any] = {
            "tipoDocumento": "36",
            "numDocumento": clean_nit,
            "nrc": clean_nrc or None,
            "nombre": tenant.nombre_emisor,
            "codActividad": tenant.cod_actividad,
            "descActividad": tenant.desc_actividad,
            "nombreComercial": (
                tenant.nombre_comercial.strip()
                if (tenant.nombre_comercial or "").strip()
                else tenant.nombre_emisor
            ),
            "direccion": {
                "departamento": dept_code,
                "municipio": muni_code,
                "distrito": dist_code,
                "complemento": tenant.direccion_texto,
            },
            "telefono": tenant.telefono,
            "correo": tenant.correo,
            "codEstable": tenant.cod_estable_mh or "M001",
            "codPuntoVenta": tenant.cod_punto_venta_mh or "P001",
        }
    else:
        emisor_dict = {
            "nit": clean_nit,
            "nrc": clean_nrc,
            "nombre": tenant.nombre_emisor,
            "codActividad": tenant.cod_actividad,
            "descActividad": tenant.desc_actividad,
            "direccion": {
                "departamento": dept_code,
                "municipio": muni_code,
                "distrito": dist_code,
                "complemento": tenant.direccion_texto,
            },
            "telefono": tenant.telefono,
            "correo": tenant.correo,
        }
        if tipo_dte != "14":
            emisor_dict["nombreComercial"] = (
                tenant.nombre_comercial.strip()
                if (tenant.nombre_comercial or "").strip()
                else tenant.nombre_emisor
            )
        if tipo_dte not in ("05", "06"):
            emisor_dict["codEstable"] = tenant.cod_estable_mh or "M001"
            emisor_dict["codPuntoVenta"] = tenant.cod_punto_venta_mh or "P001"
        if tipo_dte == "11":
            # FEX v3 (fe-fex-v3.json): sin tipoEstablecimiento, incluye tipoRegimen (CAT-033)
            raw_emisor = root.get("emisor") if isinstance(root.get("emisor"), dict) else {}
            emisor_dict["tipoItemExpor"] = int(raw_emisor.get("tipoItemExpor") or 1)
            emisor_dict["recintoFiscal"] = raw_emisor.get("recintoFiscal")
            emisor_dict["tipoRegimen"] = raw_emisor.get("tipoRegimen")
            emisor_dict["regimen"] = raw_emisor.get("regimen")

    dte_obj["emisor"] = emisor_dict

    # 4. Receptor
    raw_receptor = root.get("receptor")
    rec_tipo_doc: str | None = None
    rec_num_doc: str | None = None
    rec_nrc: str | None = None
    rec_nombre: str | None = None
    rec_cod_act: str | None = None
    rec_desc_act: str | None = None
    rec_depto: str | None = None
    rec_muni: str | None = None
    rec_dist: str | None = None
    rec_dir_texto: str | None = None
    rec_telefono: str | None = None
    rec_correo: str | None = None
    rec_nombre_comercial: str | None = None

    if isinstance(raw_receptor, dict):
        rec_tipo_doc = raw_receptor.get("tipoDocumento")
        rec_num_doc = raw_receptor.get("numDocumento") or raw_receptor.get("nit")
        if tipo_dte == "03" and not rec_tipo_doc and rec_num_doc:
            rec_tipo_doc = "36"
        rec_nrc = raw_receptor.get("nrc")
        rec_nombre = raw_receptor.get("nombre")
        rec_cod_act = raw_receptor.get("codActividad")
        rec_desc_act = raw_receptor.get("descActividad")
        rec_telefono = raw_receptor.get("telefono")
        rec_correo = raw_receptor.get("correo")
        rec_nombre_comercial = raw_receptor.get("nombreComercial")

        raw_dir = raw_receptor.get("direccion")
        if isinstance(raw_dir, dict):
            rec_depto = raw_dir.get("catDepartamento") or raw_dir.get("departamento")
            rec_muni = raw_dir.get("catMunicipio") or raw_dir.get("municipio")
            rec_dist = raw_dir.get("catDistrito") or raw_dir.get("distrito")
            rec_dir_texto = raw_dir.get("texto") or raw_dir.get("complemento")
    else:
        rec_num_doc = _clean_digits(receptor_documento)
        if rec_num_doc:
            if len(rec_num_doc) == 9:
                rec_tipo_doc = "13"
            elif len(rec_num_doc) == 14:
                rec_tipo_doc = "36"
        rec_nombre = receptor_nombre

    # Fallback para traslados internos en Nota de Remisión (04)
    if tipo_dte == "04" and (not (rec_nombre or "").strip() or not (rec_num_doc or "").strip()):
        rec_nombre = tenant.nombre_emisor
        rec_num_doc = clean_nit
        rec_tipo_doc = "36"
        rec_nrc = clean_nrc
        rec_cod_act = tenant.cod_actividad or "62010"
        rec_desc_act = tenant.desc_actividad or "Programación informática"
        rec_depto = dept_code
        rec_muni = tenant.cat_municipio or muni_code
        rec_dist = dist_code
        rec_dir_texto = tenant.direccion_texto
        rec_telefono = tenant.telefono
        rec_correo = tenant.correo
        rec_nombre_comercial = tenant.nombre_comercial or tenant.nombre_emisor

    # Aviso Mandatario DGII (05/09/2024): en Factura (01) < $25,000 no es obligatorio exigir datos al receptor
    is_anonymous_fe = (
        tipo_dte == "01"
        and raw_receptor is None
        and not (rec_nombre or "").strip()
        and not (rec_num_doc or "").strip()
        and monto_total < Decimal("25000.00")
    )

    if not is_anonymous_fe and not (rec_nombre or "").strip():
        raise DomainValidationError("El nombre del receptor es obligatorio.")

    if rec_num_doc:
        clean_doc = rec_num_doc.replace("-", "").strip()
        if tipo_dte != "11":
            if rec_tipo_doc == "36" and len(clean_doc) not in (9, 14):
                raise DomainValidationError(
                    "El NIT del receptor no cumple con el formato de Hacienda. "
                    f"Debe contener exactamente 9 o 14 dígitos. El valor ingresado '{rec_num_doc}' tiene {len(clean_doc)} dígitos."
                )
            if rec_tipo_doc == "13" and len(clean_doc) != 9:
                raise DomainValidationError(
                    "El DUI del receptor no cumple con el formato de Hacienda. "
                    f"Debe contener exactamente 9 dígitos. El valor ingresado '{rec_num_doc}' tiene {len(clean_doc)} dígitos."
                )
        rec_num_doc = clean_doc

    requires_full_tax = tipo_dte in ("03", "04", "05", "06", "07")
    if requires_full_tax:
        if not (rec_tipo_doc or "").strip() and tipo_dte != "03":
            raise DomainValidationError("El tipo de documento del receptor es obligatorio.")
        if not (rec_num_doc or "").strip():
            raise DomainValidationError("El número de documento del receptor es obligatorio.")
        if tipo_dte == "03" and not (rec_nrc or "").strip():
            raise DomainValidationError(
                "El número de registro de contribuyente (NRC) del receptor es obligatorio para Crédito Fiscal."
            )
        if not (rec_cod_act or "").strip():
            rec_cod_act = "62010"
        if not (rec_desc_act or "").strip():
            rec_desc_act = "Programación informática"
        if not rec_depto or not re.match(r"^\d{2}$", rec_depto):
            rec_depto = dept_code
        if not rec_muni or not re.match(r"^\d{2,4}$", rec_muni):
            rec_muni = tenant.cat_municipio or muni_code
        if not (rec_dir_texto or "").strip():
            rec_dir_texto = "San Salvador, El Salvador"
    elif tipo_dte == "14":
        # FSE v2 (fe-fse-v2.json): receptor.direccion es objeto obligatorio
        if not (rec_tipo_doc or "").strip():
            rec_tipo_doc = "13" if rec_num_doc and len(rec_num_doc) == 9 else "36"
        if not (rec_num_doc or "").strip():
            raise DomainValidationError("El número de documento del sujeto excluido es obligatorio.")
        if not rec_depto or not re.match(r"^\d{2}$", rec_depto):
            rec_depto = dept_code
        if not rec_muni or not re.match(r"^\d{2,4}$", rec_muni):
            rec_muni = tenant.cat_municipio or muni_code
        if not (rec_dir_texto or "").strip():
            rec_dir_texto = "San Salvador, El Salvador"
    elif tipo_dte == "15":
        if not (rec_tipo_doc or "").strip():
            rec_tipo_doc = "36" if rec_num_doc and len(rec_num_doc) == 14 else "13"
        if not (rec_num_doc or "").strip():
            raise DomainValidationError("El número de documento del donante es obligatorio.")
    elif tipo_dte != "11":
        if rec_depto and not re.match(r"^\d{2}$", rec_depto):
            raise DomainValidationError(
                "El código de departamento del receptor debe tener 2 dígitos (CAT-012)."
            )
        if rec_muni and not re.match(r"^\d{2,4}$", rec_muni):
            raise DomainValidationError(
                "El código de municipio del receptor debe tener entre 2 y 4 dígitos (CAT-013)."
            )

    if rec_depto or rec_muni or rec_dist:
        resolved_rec_depto, resolved_rec_muni, resolved_rec_dist = resolve_address_geo(
            dept=rec_depto,
            muni=rec_muni,
            dist=rec_dist,
            fallback=(dept_code, muni_code, dist_code),
        )
    else:
        resolved_rec_depto = None
        resolved_rec_muni = None
        resolved_rec_dist = None

    clean_rec_nit = _clean_digits(rec_num_doc)
    clean_rec_nrc = _clean_digits(rec_nrc)
    if not (rec_nombre_comercial or "").strip():
        rec_nombre_comercial = rec_nombre

    direccion_rec = (
        {
            "departamento": resolved_rec_depto or dept_code,
            "municipio": resolved_rec_muni or muni_code,
            "distrito": resolved_rec_dist or dist_code,
            "complemento": rec_dir_texto or "El Salvador",
        }
        if (resolved_rec_depto or resolved_rec_muni or rec_dir_texto)
        else None
    )

    if tipo_dte == "03":
        dte_obj["receptor"] = {
            "nit": clean_rec_nit,
            "nrc": clean_rec_nrc,
            "nombre": rec_nombre,
            "codActividad": rec_cod_act,
            "descActividad": rec_desc_act,
            "nombreComercial": rec_nombre_comercial,
            "direccion": direccion_rec,
            "telefono": rec_telefono,
            "correo": rec_correo,
        }
    elif tipo_dte in ("04", "05", "06", "07"):
        rep_dict: dict[str, Any] = {
            "tipoDocumento": rec_tipo_doc or "36",
            "numDocumento": rec_num_doc,
            "nrc": clean_rec_nrc,
            "nombre": rec_nombre,
            "codActividad": rec_cod_act,
            "descActividad": rec_desc_act,
            "nombreComercial": rec_nombre_comercial,
            "direccion": direccion_rec,
            "telefono": rec_telefono,
            "correo": rec_correo,
        }
        if tipo_dte == "04":
            bien_titulo = (
                raw_receptor.get("bienTitulo", "01") if isinstance(raw_receptor, dict) else "01"
            )
            rep_dict["bienTitulo"] = bien_titulo or "01"
        dte_obj["receptor"] = rep_dict
    elif tipo_dte == "11":
        raw_r = raw_receptor if isinstance(raw_receptor, dict) else {}
        dte_obj["receptor"] = {
            "nombre": rec_nombre,
            "tipoDocumento": rec_tipo_doc or "37",
            "numDocumento": rec_num_doc or "N/A",
            "nombreComercial": rec_nombre_comercial,
            "codPais": str(raw_r.get("codPais") or "9304"),
            "nombrePais": str(raw_r.get("nombrePais") or "ESTADOS UNIDOS"),
            "complemento": raw_r.get("complemento") or rec_dir_texto or "Exterior",
            "tipoPersona": int(raw_r.get("tipoPersona") or 2),
            "descActividad": rec_desc_act or "Comercio Internacional",
            "telefono": rec_telefono,
            "correo": rec_correo,
        }
    elif tipo_dte == "14":
        dte_obj["receptor"] = {
            "tipoDocumento": rec_tipo_doc,
            "numDocumento": rec_num_doc,
            "nombre": rec_nombre,
            "codActividad": rec_cod_act or None,
            "descActividad": rec_desc_act or None,
            "direccion": direccion_rec,
            "telefono": rec_telefono,
            "correo": rec_correo,
        }
    elif tipo_dte == "15":
        raw_r = raw_receptor if isinstance(raw_receptor, dict) else {}
        dte_obj["receptor"] = {
            "tipoDocumento": rec_tipo_doc or "36",
            "numDocumento": rec_num_doc,
            "nrc": clean_rec_nrc,
            "nombre": rec_nombre,
            "codActividad": rec_cod_act or None,
            "descActividad": rec_desc_act or None,
            "direccion": direccion_rec,
            "telefono": rec_telefono,
            "correo": rec_correo,
            "codDomiciliado": int(raw_r.get("codDomiciliado") or 1),
            "codPais": str(raw_r.get("codPais") or "9300"),
        }
    else:  # 01 Factura Electrónica v2
        if is_anonymous_fe:
            dte_obj["receptor"] = None
        else:
            dte_obj["receptor"] = {
                "tipoDocumento": rec_tipo_doc,
                "numDocumento": rec_num_doc,
                "nrc": clean_rec_nrc,
                "nombre": rec_nombre,
                "codActividad": None,
                "descActividad": None,
                "direccion": direccion_rec,
                "telefono": rec_telefono,
                "correo": rec_correo,
            }

    # 5. Otros Documentos, Venta Tercero y Compra Tercero
    if tipo_dte in ("01", "03", "11"):
        dte_obj["otrosDocumentos"] = root.get("otrosDocumentos") or None
    elif tipo_dte == "15":
        raw_otros = root.get("otrosDocumentos")
        if isinstance(raw_otros, list) and len(raw_otros) > 0:
            dte_obj["otrosDocumentos"] = raw_otros
        else:
            dte_obj["otrosDocumentos"] = [
                {
                    "codDocAsociado": 1,
                    "descDocumento": "Comprobante de Donación",
                    "detalleDocumento": "Respaldo administrativo de donación recibida",
                }
            ]

    if tipo_dte not in ("07", "14", "15"):
        dte_obj["ventaTercero"] = root.get("ventaTercero") or None
    if tipo_dte == "11":
        # FEX v3 (oneOf: ventaTercero y compraTercero son mutuamente excluyentes)
        compra_t = root.get("compraTercero") or None
        if dte_obj.get("ventaTercero") is not None and compra_t is not None:
            raise DomainValidationError(
                "En Factura de Exportación v3 no se pueden enviar 'ventaTercero' y 'compraTercero' simultáneamente."
            )
        dte_obj["compraTercero"] = compra_t

    # 6. Cuerpo Documento (Ítems)
    separa_iva = tipo_dte in ("03", "05", "06")
    raw_items = root.get("cuerpoDocumento")
    items_list: list[dict[str, Any]] = []
    total_gravada_sum = 0.0
    total_iva_sum = 0.0
    total_iva_rete_sum = 0.0

    def _build_item(
        num_item: int,
        tipo_item: int,
        num_doc: str | None,
        codigo: str,
        descripcion: str,
        cantidad: float,
        uni_medida: int,
        precio_uni: float,
        venta_gravada: float,
        iva_item: float,
        iva13_item: float,
        iva_rete_item: float,
        es_gravada: bool,
    ) -> dict[str, Any]:
        if tipo_dte == "14":
            compra = round(cantidad * precio_uni, 2)
            return {
                "numItem": num_item,
                "tipoItem": tipo_item,
                "cantidad": cantidad,
                "codigo": codigo,
                "uniMedida": uni_medida,
                "descripcion": descripcion,
                "precioUni": precio_uni,
                "montoDescu": 0.0,
                "compra": compra,
            }
        if tipo_dte == "04":
            return {
                "numItem": num_item,
                "tipoItem": tipo_item,
                "numeroDocumento": num_doc,
                "codigo": codigo,
                "codTributo": None,
                "descripcion": descripcion,
                "cantidad": cantidad,
                "uniMedida": uni_medida,
                "precioUni": precio_uni,
                "montoDescu": 0.0,
                "ventaNoSuj": 0.0,
                "ventaExenta": venta_gravada,
                "ventaGravada": 0.0,
                "tributos": None,
            }
        if tipo_dte in ("05", "06"):
            # Normativa DTE 2.0 Anexo IV (Campos 96 y 100):
            # - Cuando ajusta CCF (03): IVA 13% va en tributos=["20"] y totalIva DEBE ser 0.0
            # - Cuando ajusta CRE (07): tributos=None y totalIva = IVA 13%
            is_cre_ref = related_doc_tipo == "07"
            return {
                "numItem": num_item,
                "tipoItem": tipo_item,
                "numeroDocumento": num_doc or related_doc_num or "",
                "cantidad": cantidad,
                "codigo": codigo,
                "codTributo": None,
                "uniMedida": uni_medida,
                "descripcion": descripcion,
                "precioUni": precio_uni,
                "montoDescu": 0.0,
                "ventaNoSuj": 0.0,
                "ventaExenta": 0.0,
                "ventaGravada": venta_gravada,
                "tributos": None if is_cre_ref else (["20"] if es_gravada else None),
                "noGravado": 0.0,
                "ivaPerci": 0.0,
                "totalIva": iva13_item if is_cre_ref else 0.0,
                "ivaRete": iva_rete_item,
            }
        if tipo_dte == "03":
            return {
                "numItem": num_item,
                "tipoItem": tipo_item,
                "numeroDocumento": num_doc,
                "codigo": codigo,
                "codTributo": None,
                "descripcion": descripcion,
                "cantidad": cantidad,
                "uniMedida": uni_medida,
                "precioUni": precio_uni,
                "montoDescu": 0.0,
                "ventaNoSuj": 0.0,
                "ventaExenta": 0.0,
                "ventaGravada": venta_gravada,
                "tributos": ["20"] if es_gravada else None,
                "psv": 0.0,
                "noGravado": 0.0,
            }
        if tipo_dte == "11":
            # FEX v3 (fe-fex-v3.json): agrega tipoItem, numeroDocumento, codTributo
            return {
                "numItem": num_item,
                "tipoItem": tipo_item,
                "numeroDocumento": num_doc,
                "cantidad": cantidad,
                "codigo": codigo,
                "codTributo": None,
                "uniMedida": uni_medida,
                "descripcion": descripcion,
                "precioUni": precio_uni,
                "montoDescu": 0.0,
                "ventaGravada": venta_gravada,
                "tributos": None,
                "noGravado": 0.0,
            }
        # 01 Factura Electrónica v2
        return {
            "numItem": num_item,
            "tipoItem": tipo_item,
            "numeroDocumento": num_doc,
            "codigo": codigo,
            "codTributo": None,
            "descripcion": descripcion,
            "cantidad": cantidad,
            "uniMedida": uni_medida,
            "precioUni": precio_uni,
            "montoDescu": 0.0,
            "ventaNoSuj": 0.0,
            "ventaExenta": 0.0,
            "ventaGravada": venta_gravada,
            "tributos": None,
            "psv": 0.0,
            "noGravado": 0.0,
            "ivaItem": iva_item,
        }

    if tipo_dte == "07" and isinstance(raw_items, list):
        # Comprobante de Retención v2 (fe-cr-v2.json)
        if len(raw_items) == 0:
            raise DomainValidationError("El Comprobante de Retención requiere al menos un ítem.")
        for idx, item in enumerate(raw_items, start=1):
            monto_sujeto = round(
                float(item.get("montoSujetoGrav") or item.get("montoSujeto") or 0.0), 2
            )
            if not math.isfinite(monto_sujeto) or monto_sujeto <= 0 or monto_sujeto > 10_000_000:
                raise DomainValidationError(
                    "El monto sujeto a retención debe ser mayor que 0 y válido."
                )
            cod_ret = str(item.get("codigoRetencionMH") or "22")
            if cod_ret == "22":
                iva_retenido = round(monto_sujeto * 0.01, 2)
            elif cod_ret == "C4":
                iva_retenido = round(monto_sujeto * 0.13, 2)
            else:
                iva_retenido = round(float(item.get("ivaRetenido") or monto_sujeto * 0.01), 2)
                if not math.isfinite(iva_retenido) or iva_retenido < 0 or iva_retenido > monto_sujeto:
                    raise DomainValidationError("El monto de ivaRetenido no es válido.")

            total_gravada_sum += monto_sujeto
            total_iva_rete_sum += iva_retenido
            total_iva_sum += round(monto_sujeto * 0.13, 2)
            items_list.append(
                {
                    "numItem": int(item.get("numItem", idx)),
                    "tipoDte": item.get("tipoDte") or item.get("tipoDoc") or "03",
                    "tipoGeneracion": int(item.get("tipoGeneracion") or 2),
                    "numeroDocumento": item.get("numeroDocumento") or item.get("numDocumento"),
                    "fechaEmision": item.get("fechaEmision") or now_sv.strftime("%Y-%m-%d"),
                    "montoSujetoGrav": monto_sujeto,
                    "codigoRetencionMH": cod_ret,
                    "ivaRetenido": iva_retenido,
                    "descripcion": item.get("descripcion") or "Retención de IVA",
                }
            )
    elif tipo_dte == "15" and isinstance(raw_items, list):
        # Comprobante de Donación v2 (fe-cd-v2.json)
        if len(raw_items) == 0:
            raise DomainValidationError("El Comprobante de Donación requiere al menos un ítem.")
        for idx, item in enumerate(raw_items, start=1):
            qty = float(item.get("cantidad", 1.0))
            valor_uni = float(item.get("valorUni", item.get("precioUni", 0.0)))
            if not math.isfinite(qty) or qty <= 0 or qty > 1_000_000:
                raise DomainValidationError(f"Ítem #{idx}: cantidad inválida.")
            if not math.isfinite(valor_uni) or valor_uni < 0 or valor_uni > 10_000_000:
                raise DomainValidationError(f"Ítem #{idx}: valorUni inválido.")
            valor = round(qty * valor_uni, 2)
            total_gravada_sum += valor
            items_list.append(
                {
                    "numItem": int(item.get("numItem", idx)),
                    "tipoDonacion": int(item.get("tipoDonacion") or 1),
                    "cantidad": qty,
                    "codigo": str(item.get("codigo") or f"DON-{idx}"),
                    "uniMedida": int(item.get("uniMedida") or 99),
                    "descripcion": str(item.get("descripcion") or "Donación recibida"),
                    "tipoDepreciacion": float(item.get("tipoDepreciacion") or 0.0),
                    "valorUni": round(valor_uni, 2),
                    "valor": valor,
                }
            )
    elif isinstance(raw_items, list) and len(raw_items) > 0:
        for idx, item in enumerate(raw_items, start=1):
            qty = float(item.get("cantidad", 1.0))
            desc = str(item.get("descripcion") or "Servicios profesionales")
            price_input = float(item.get("precioUni", float(monto_total)))

            if not math.isfinite(qty) or qty <= 0 or qty > 1_000_000:
                raise DomainValidationError(
                    f"Ítem #{idx}: la cantidad debe ser mayor que 0 y menor o igual a 1,000,000."
                )
            if not math.isfinite(price_input) or price_input < 0 or price_input > 10_000_000:
                raise DomainValidationError(
                    f"Ítem #{idx}: el precio unitario debe ser mayor o igual a 0 y válido."
                )

            iva_item = 0.0
            iva13_item = 0.0
            iva_rete_item = 0.0
            if tipo_dte == "01":
                price_net = price_input
                venta_gravada = round(qty * price_net, 2)
                if "ventaGravada" in item and item["ventaGravada"] is not None:
                    client_vg = float(item["ventaGravada"])
                    if not math.isfinite(client_vg) or abs(client_vg - venta_gravada) > 0.02:
                        raise DomainValidationError(
                            f"Ítem #{idx}: ventaGravada inconsistente con cantidad * precioUni."
                        )
                iva_item = round(venta_gravada * 0.13 / 1.13, 2)
                iva13_item = iva_item
            elif tipo_dte in ("05", "06") and "ventaGravada" in item and item["ventaGravada"] is not None:
                price_net = price_input
                venta_gravada = round(qty * price_net, 2)
                client_vg = float(item["ventaGravada"])
                if not math.isfinite(client_vg) or abs(client_vg - venta_gravada) > 0.02:
                    raise DomainValidationError(
                        f"Ítem #{idx}: ventaGravada inconsistente con cantidad * precioUni."
                    )
                iva_rete_item = round(float(item.get("ivaRete") or 0.0), 2)
                if not math.isfinite(iva_rete_item) or iva_rete_item < 0:
                    raise DomainValidationError(f"Ítem #{idx}: ivaRete no puede ser negativo.")
                iva13_item = round(venta_gravada * 0.13, 2)
                iva_item = iva13_item
            elif separa_iva:
                price_net = round(price_input / 1.13, 6)
                venta_gravada = round(qty * price_net, 2)
                if venta_gravada > 0:
                    iva13_item = round(venta_gravada * 0.13, 2)
            else:
                price_net = price_input
                venta_gravada = round(qty * price_net, 2)
                if venta_gravada > 0 and tipo_dte not in ("11", "14", "04"):
                    iva_item = round(venta_gravada * 0.13 / 1.13, 2)

            total_gravada_sum += venta_gravada
            total_iva_sum += iva13_item if separa_iva else iva_item
            total_iva_rete_sum += iva_rete_item

            tipo_item = int(item.get("tipoItem", 1))
            uni_medida = int(item.get("uniMedida", 59))
            codigo = str(item.get("codigo") or f"PROD-{idx}")
            item_num_doc = item.get("numeroDocumento") or related_doc_num

            items_list.append(
                _build_item(
                    idx,
                    tipo_item,
                    item_num_doc,
                    codigo,
                    desc,
                    qty,
                    uni_medida,
                    price_net,
                    venta_gravada,
                    iva_item,
                    iva13_item,
                    iva_rete_item,
                    venta_gravada > 0,
                )
            )
    else:
        price_input = float(monto_total)
        if not math.isfinite(price_input) or price_input < 0 or price_input > 10_000_000:
            raise DomainValidationError("El montoTotal debe ser mayor o igual a 0 y válido.")
        if separa_iva:
            price_net = round(price_input / 1.13, 6)
            venta_gravada = round(price_net, 2)
            iva13_item = round(venta_gravada * 0.13, 2) if venta_gravada > 0 else 0.0
            iva_item = iva13_item
        else:
            price_net = price_input
            venta_gravada = round(price_net, 2)
            iva_item = round(venta_gravada * 0.13 / 1.13, 2) if venta_gravada > 0 else 0.0
            iva13_item = iva_item

        total_gravada_sum = venta_gravada
        total_iva_sum = iva_item
        items_list.append(
            _build_item(
                1,
                2,
                related_doc_num,
                "PROD-1",
                "Servicios de TI",
                1.0,
                99,
                price_net,
                venta_gravada,
                iva_item,
                iva13_item,
                0.0,
                venta_gravada > 0,
            )
        )

    dte_obj["cuerpoDocumento"] = items_list

    # 7. Resumen
    sub_total = round(total_gravada_sum, 2)
    total_iva = round(total_iva_sum, 2)
    total_pagar = round((sub_total + total_iva) if separa_iva else sub_total, 2)

    res_el = root.get("resumen") if isinstance(root.get("resumen"), dict) else {}
    condicion_operacion = int(res_el.get("condicionOperacion") or 1)
    forma_pago = str(res_el.get("formaPago") or "01")
    plazo_default = res_el.get("plazo")
    periodo_raw = res_el.get("periodo")
    periodo_default = int(periodo_raw) if periodo_raw is not None else None
    referencia_default = res_el.get("referencia")

    if condicion_operacion == 2:
        plazo_default = plazo_default or "01"
        periodo_default = periodo_default if periodo_default is not None else 30
    elif condicion_operacion == 1:
        plazo_default = None
        periodo_default = None

    def _parse_pagos(total_monto: float, *, include_plazo: bool = True) -> list[dict[str, Any]]:
        pagos_raw = res_el.get("pagos")
        pagos_out: list[dict[str, Any]] = []
        if isinstance(pagos_raw, list) and len(pagos_raw) > 0:
            for pgo in pagos_raw:
                entry: dict[str, Any] = {
                    "codigo": pgo.get("codigo") or forma_pago,
                    "montoPago": round(float(pgo.get("montoPago", total_monto)), 2),
                    "referencia": pgo.get("referencia", referencia_default),
                }
                if include_plazo:
                    p_plazo = pgo.get("plazo", plazo_default)
                    p_per = pgo.get("periodo", periodo_default)
                    p_per_int = int(p_per) if p_per is not None else None
                    if condicion_operacion == 1:
                        p_plazo = None
                        p_per_int = None
                    elif condicion_operacion == 2:
                        p_plazo = p_plazo or "01"
                        p_per_int = p_per_int if p_per_int is not None else 30
                    entry["plazo"] = p_plazo
                    entry["periodo"] = p_per_int
                pagos_out.append(entry)
            return pagos_out
        base_entry: dict[str, Any] = {
            "codigo": forma_pago,
            "montoPago": round(total_monto, 2),
            "referencia": referencia_default,
        }
        if include_plazo:
            base_entry["plazo"] = plazo_default
            base_entry["periodo"] = periodo_default
        return [base_entry]

    if tipo_dte == "14":
        rete_renta = round(float(res_el.get("reteRenta") or 0.0), 2)
        if not math.isfinite(rete_renta) or rete_renta < 0 or rete_renta > sub_total:
            raise DomainValidationError(
                "La retención de renta (reteRenta) debe estar entre 0 y el subtotal de la compra."
            )
        fse_total = round(sub_total - rete_renta, 2)
        dte_obj["resumen"] = {
            "totalCompra": sub_total,
            "descu": 0.0,
            "totalDescu": 0.0,
            "subTotal": sub_total,
            "reteRenta": rete_renta,
            "totalPagar": fse_total,
            "totalLetras": number_to_words(fse_total),
            "condicionOperacion": condicion_operacion,
            "pagos": _parse_pagos(fse_total),
            "observaciones": res_el.get("observaciones"),
        }
    elif tipo_dte == "04":
        dte_obj["resumen"] = {
            "totalNoSuj": 0.0,
            "totalExenta": sub_total,
            "totalGravada": 0.0,
            "subTotalVentas": sub_total,
            "descuNoSuj": 0.0,
            "descuExenta": 0.0,
            "descuGravada": 0.0,
            "porcentajeDescuento": 0.0,
            "totalDescu": 0.0,
            "tributos": None,
            "subTotal": sub_total,
            "montoTotalOperacion": sub_total,
            "totalLetras": number_to_words(sub_total),
            "observaciones": res_el.get("observaciones"),
        }
    elif tipo_dte in ("05", "06"):
        # Normativa DTE 2.0 Anexo IV (Campos 100, 144, 146, 150):
        # - Ajuste sobre CCF (03): tributos=[{"codigo":"20",...}], totalIva=0.0, codigoRetencionMH=None
        # - Ajuste sobre CRE (07): tributos=None, totalIva=sum(item.totalIva), montoTotalOperacion=ivaRete
        is_cre_ref = related_doc_tipo == "07"
        total_gravada_in = sub_total
        tributo_iva13 = round(total_gravada_in * 0.13, 2)
        total_iva_rete = round(
            float(res_el.get("ivaRete") if res_el.get("ivaRete") is not None else total_iva_rete_sum),
            2,
        )
        if not math.isfinite(total_iva_rete) or total_iva_rete < 0:
            raise DomainValidationError("ivaRete no puede ser negativo.")
        if is_cre_ref:
            nc_monto_op = total_iva_rete
            nc_total = total_iva_rete
            nc_tributos = None
            nc_total_iva = tributo_iva13
            nc_cod_ret = res_el.get("codigoRetencionMH") or "22"
        else:
            nc_monto_op = round(total_gravada_in + tributo_iva13, 2)
            nc_total = round(nc_monto_op - total_iva_rete, 2)
            nc_tributos = (
                [
                    {
                        "codigo": "20",
                        "descripcion": "Impuesto al Valor Agregado",
                        "valor": tributo_iva13,
                    }
                ]
                if tributo_iva13 > 0
                else None
            )
            nc_total_iva = 0.0
            nc_cod_ret = None
        nc_res: dict[str, Any] = {
            "totalNoSuj": 0.0,
            "totalExenta": 0.0,
            "totalGravada": total_gravada_in,
            "subTotalVentas": total_gravada_in,
            "totalDescu": 0.0,
            "tributos": nc_tributos,
            "montoTotalOperacion": nc_monto_op,
            "ivaPerci": 0.0,
            "totalIva": nc_total_iva,
            "ivaRete": total_iva_rete,
            "totalNoGravado": 0.0,
            "totalPagar": nc_total,
            "totalLetras": number_to_words(nc_total),
            "condicionOperacion": condicion_operacion,
            "observaciones": res_el.get("observaciones"),
            "codigoRetencionMH": nc_cod_ret,
        }
        if tipo_dte == "06":
            nc_res["numPagoElectronico"] = res_el.get("numPagoElectronico")
        dte_obj["resumen"] = nc_res
    elif tipo_dte == "07":
        # Comprobante de Retención v2 (fe-cr-v2.json)
        total_sujeto = round(sub_total, 2)
        total_ret = round(total_iva_rete_sum, 2)
        dte_obj["resumen"] = {
            "totalSujetoRetencion": total_sujeto,
            "totalIva": total_iva,
            "totalIvaRetenido": total_ret,
            "totalLetras": number_to_words(total_ret),
            "observaciones": res_el.get("observaciones"),
        }
    elif tipo_dte == "03":
        dte_obj["resumen"] = {
            "totalNoSuj": 0.0,
            "totalExenta": 0.0,
            "totalGravada": sub_total,
            "subTotalVentas": sub_total,
            "descuNoSuj": 0.0,
            "descuExenta": 0.0,
            "descuGravada": 0.0,
            "porcentajeDescuento": 0.0,
            "totalDescu": 0.0,
            "tributos": (
                [
                    {
                        "codigo": "20",
                        "descripcion": "Impuesto al Valor Agregado",
                        "valor": total_iva,
                    }
                ]
                if total_iva > 0
                else None
            ),
            "subTotal": sub_total,
            "ivaPerci": 0.0,
            "ivaRete": 0.0,
            "montoTotalOperacion": total_pagar,
            "totalNoGravado": 0.0,
            "totalPagar": total_pagar,
            "totalLetras": number_to_words(total_pagar),
            "saldoFavor": 0.0,
            "condicionOperacion": condicion_operacion,
            "pagos": _parse_pagos(total_pagar),
            "numPagoElectronico": res_el.get("numPagoElectronico"),
            "observaciones": res_el.get("observaciones"),
        }
    elif tipo_dte == "11":
        # Factura de Exportación v3 (fe-fex-v3.json)
        flete = round(float(res_el.get("flete") or 0.0), 2)
        seguro = round(float(res_el.get("seguro") or 0.0), 2)
        if not math.isfinite(flete) or flete < 0 or not math.isfinite(seguro) or seguro < 0:
            raise DomainValidationError(
                "Los montos de flete y seguro deben ser mayores o iguales a 0."
            )
        fex_total = round(sub_total + flete + seguro, 2)
        raw_incoterm = str(res_el.get("codIncoterms") or "09").strip().upper()
        if raw_incoterm in INCOTERMS_LEGACY_MAP:
            cod_incoterm, default_desc_incoterm = INCOTERMS_LEGACY_MAP[raw_incoterm]
        else:
            cod_incoterm = raw_incoterm[:2]
            default_desc_incoterm = "FOB-Libre a bordo"
        dte_obj["resumen"] = {
            "totalGravada": sub_total,
            "descuGravada": 0.0,
            "porcentajeDescuento": 0.0,
            "totalDescu": 0.0,
            "seguro": seguro,
            "flete": flete,
            "tributos": None,
            "montoTotalOperacion": fex_total,
            "totalNoGravado": 0.0,
            "totalNoOnerosas": 0.0,
            "totalPagar": fex_total,
            "totalLetras": number_to_words(fex_total),
            "saldoFavor": 0.0,
            "condicionOperacion": condicion_operacion,
            "pagos": _parse_pagos(fex_total),
            "codIncoterms": cod_incoterm,
            "descIncoterms": res_el.get("descIncoterms") or default_desc_incoterm,
            "numPagoElectronico": res_el.get("numPagoElectronico"),
            "observaciones": res_el.get("observaciones"),
        }
    elif tipo_dte == "15":
        # Comprobante de Donación v2 (fe-cd-v2.json)
        dte_obj["resumen"] = {
            "valorTotal": sub_total,
            "totalLetras": number_to_words(sub_total),
            "pagos": _parse_pagos(sub_total, include_plazo=False),
        }
    else:  # 01 Factura Electrónica v2
        dte_obj["resumen"] = {
            "totalNoSuj": 0.0,
            "totalExenta": 0.0,
            "totalGravada": sub_total,
            "subTotalVentas": sub_total,
            "descuNoSuj": 0.0,
            "descuExenta": 0.0,
            "descuGravada": 0.0,
            "porcentajeDescuento": 0.0,
            "totalDescu": 0.0,
            "tributos": None,
            "subTotal": sub_total,
            "ivaRete": 0.0,
            "montoTotalOperacion": total_pagar,
            "totalNoGravado": 0.0,
            "totalPagar": total_pagar,
            "totalLetras": number_to_words(total_pagar),
            "totalIva": total_iva,
            "saldoFavor": 0.0,
            "condicionOperacion": condicion_operacion,
            "pagos": _parse_pagos(total_pagar),
            "numPagoElectronico": res_el.get("numPagoElectronico"),
            "observaciones": res_el.get("observaciones"),
        }

    # 8. Apéndice
    raw_apendice = root.get("apendice")
    if isinstance(raw_apendice, list):
        ap_list = [
            {
                "campo": item["campo"],
                "etiqueta": item["etiqueta"],
                "valor": item["valor"],
            }
            for item in raw_apendice
            if isinstance(item, dict)
            and item.get("campo") is not None
            and item.get("etiqueta") is not None
            and item.get("valor") is not None
        ]
        dte_obj["apendice"] = ap_list if ap_list else None
    else:
        dte_obj["apendice"] = None

    # 9. Validación estructural obligatoria contra JSON Schema oficial DTE 2.0 del MH
    validate_mh_payload(tipo_dte, dte_obj)

    return json.dumps(dte_obj, separators=(",", ":"), ensure_ascii=False)
