import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel


class CamelModel(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        from_attributes=True,
    )


class RegisterTenantRequest(CamelModel):
    nombre_emisor: str
    nit: str
    nrc: str
    certificado_pfx_base64: str
    certificado_password: str
    api_password: str
    ambiente: str = "00"  # "00" Sandbox, "01" Producción
    canal_comercial: str = "HYBRID"  # API_ONLY | SAAS_WEB | HYBRID
    nombre_responsable: str | None = None
    tipo_doc_responsable: str | None = None
    numero_doc_responsable: str | None = None
    tipo_establecimiento: str | None = None
    cod_estable_mh: str | None = Field(default=None, alias="codEstableMH")
    cod_punto_venta_mh: str | None = Field(default=None, alias="codPuntoVentaMH")
    cod_actividad: str | None = None
    desc_actividad: str | None = None
    nombre_comercial: str | None = None
    cat_departamento: str | None = None
    cat_municipio: str | None = None
    cat_distrito: str | None = None
    direccion_texto: str | None = None
    telefono: str | None = None
    correo: str | None = None


class UpdateTenantRequest(CamelModel):
    nombre_emisor: str
    nit: str
    nrc: str
    certificado_pfx_base64: str | None = None
    certificado_password: str | None = None
    api_password: str | None = None
    ambiente: str = "00"
    canal_comercial: str | None = None
    nombre_responsable: str | None = None
    tipo_doc_responsable: str | None = None
    numero_doc_responsable: str | None = None
    tipo_establecimiento: str | None = None
    cod_estable_mh: str | None = Field(default=None, alias="codEstableMH")
    cod_punto_venta_mh: str | None = Field(default=None, alias="codPuntoVentaMH")
    cod_actividad: str | None = None
    desc_actividad: str | None = None
    nombre_comercial: str | None = None
    cat_departamento: str | None = None
    cat_municipio: str | None = None
    cat_distrito: str | None = None
    direccion_texto: str | None = None
    telefono: str | None = None
    correo: str | None = None


class TenantResponse(CamelModel):
    id: uuid.UUID
    nombre_emisor: str
    nit: str
    nrc: str
    ambiente: str
    canal_comercial: str = "HYBRID"
    is_active: bool = True
    has_api_key: bool = False
    nombre_responsable: str | None = None
    tipo_doc_responsable: str | None = None
    numero_doc_responsable: str | None = None
    tipo_establecimiento: str | None = None
    cod_estable_mh: str | None = Field(default=None, alias="codEstableMH")
    cod_punto_venta_mh: str | None = Field(default=None, alias="codPuntoVentaMH")
    cod_actividad: str | None = None
    desc_actividad: str | None = None
    nombre_comercial: str | None = None
    cat_departamento: str | None = None
    cat_municipio: str | None = None
    cat_distrito: str | None = None
    direccion_texto: str | None = None
    telefono: str | None = None
    correo: str | None = None
    created_at: datetime | None = None
