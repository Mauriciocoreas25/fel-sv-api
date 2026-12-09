"""Validador estructural contra los JSON Schemas oficiales DTE 2.0 del Ministerio de Hacienda (SV).

Valida en tiempo de ejecución (antes de firmar en JWS y transmitir) que el payload JSON
cumpla estrictamente con los esquemas oficiales ubicados en `app/schemas_mh/`.

Incluye override exacto basado en `Decimal` para `multipleOf`, evitando falsos positivos
por aritmética binaria IEEE-754 (ej. `2.3 % 0.01 != 0` en float binario).
"""

from __future__ import annotations

import functools
import json
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from jsonschema import Draft7Validator, FormatChecker, ValidationError, validators

from app.core.exceptions import DomainValidationError

SCHEMAS_DIR = Path(__file__).resolve().parent.parent / "schemas_mh"

SCHEMA_FILES: dict[str, str] = {
    "01": "fe-f-v2.json",
    "03": "fe-ccf-v4.json",
    "04": "fe-nr-v4.json",
    "05": "fe-nc-v4.json",
    "06": "fe-nd-v4.json",
    "07": "fe-cr-v2.json",
    "08": "fe-cl-v2.json",
    "09": "fe-dcl-v2.json",
    "11": "fe-fex-v3.json",
    "14": "fe-fse-v2.json",
    "15": "fe-cd-v2.json",
    "17": "fe-eop-v1.json",
    "18": "fe-eret-v1.json",
    "contingencia": "contingencia-schema-v4.json",
    "invalidacion": "invalidacion-schema-v3.json",
}


def _decimal_multiple_of(validator, dB, instance, schema):
    if not validator.is_type(instance, "number"):
        return
    try:
        dec_val = Decimal(str(instance))
        dec_step = Decimal(str(dB))
        if dec_step == 0:
            return
        if dec_val % dec_step != 0:
            yield ValidationError(f"{instance!r} is not a multiple of {dB}")
    except (InvalidOperation, ValueError):
        yield ValidationError(f"{instance!r} is not a valid decimal multiple of {dB}")


MHValidator = validators.extend(Draft7Validator, {"multipleOf": _decimal_multiple_of})


@functools.lru_cache(maxsize=32)
def _load_validator(doc_type: str) -> Any:
    filename = SCHEMA_FILES.get(doc_type)
    if not filename:
        return None
    schema_path = SCHEMAS_DIR / filename
    if not schema_path.exists():
        return None
    with schema_path.open("r", encoding="utf-8") as fh:
        schema = json.load(fh)
    return MHValidator(schema, format_checker=FormatChecker())


def validate_mh_payload(doc_type: str, payload: dict[str, Any]) -> None:
    """Valida `payload` contra el JSON Schema oficial DTE 2.0 del MH.

    Lanza `DomainValidationError` con la ruta exacta de los campos inválidos
    si se detectan incumplimientos estructurales antes del firmado JWS.
    """
    validator = _load_validator(doc_type)
    if validator is None:
        return

    errors = sorted(validator.iter_errors(payload), key=lambda e: list(e.path))
    if not errors:
        return

    details: list[str] = []
    for err in errors[:5]:
        path = ".".join(str(p) for p in err.path) or "(root)"
        details.append(f"{path}: {err.message}")

    raise DomainValidationError(
        f"El JSON generado para tipo '{doc_type}' no cumple con el esquema oficial DTE 2.0 del MH: "
        + " | ".join(details)
    )
