-- ==============================================================================
-- FEL-SV — Script Idempotente para Supabase (Plan Gratuito o Pro)
-- Crea el esquema aislado `felsv` dentro de la misma base de datos PostgreSQL
-- de la ferretería sin tocar ni interferir con las tablas en `public`.
--
-- Instrucciones:
--   1. Abrir Supabase -> SQL Editor -> New Query.
--   2. Pegar todo este archivo y pulsar "Run".
--   3. En Vercel configurar:
--        DB_SCHEMA=felsv
--        SERVERLESS_MODE=true
--        DATABASE_URL=<Connection String del Transaction Pooler puerto 6543>
-- ==============================================================================

CREATE SCHEMA IF NOT EXISTS felsv;

CREATE TABLE IF NOT EXISTS felsv.tenants (
    id UUID PRIMARY KEY,
    nombre_emisor VARCHAR(250) NOT NULL,
    nit VARCHAR(14) NOT NULL UNIQUE,
    nrc VARCHAR(10) NOT NULL,
    certificado_firma_encrypted BYTEA NOT NULL,
    certificado_password_encrypted VARCHAR(500) NOT NULL,
    api_password_encrypted VARCHAR(500) NOT NULL,
    api_key_hash VARCHAR(128),
    canal_comercial VARCHAR(20) NOT NULL DEFAULT 'API_ONLY',
    mh_token_encrypted TEXT,
    mh_token_expires_at TIMESTAMPTZ,
    ambiente VARCHAR(2) NOT NULL DEFAULT '00',
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    nombre_responsable VARCHAR(150),
    tipo_doc_responsable VARCHAR(2),
    numero_doc_responsable VARCHAR(25),
    tipo_establecimiento VARCHAR(2),
    cod_estable_mh VARCHAR(4),
    cod_punto_venta_mh VARCHAR(4),
    cod_actividad VARCHAR(10),
    desc_actividad VARCHAR(250),
    nombre_comercial VARCHAR(250),
    cat_departamento VARCHAR(2),
    cat_municipio VARCHAR(4),
    cat_distrito VARCHAR(2),
    direccion_texto VARCHAR(300),
    telefono VARCHAR(30),
    correo VARCHAR(150),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_felsv_tenants_nit ON felsv.tenants (nit);
CREATE INDEX IF NOT EXISTS ix_felsv_tenants_api_key_hash ON felsv.tenants (api_key_hash);

CREATE TABLE IF NOT EXISTS felsv.eventos_contingencia (
    id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES felsv.tenants(id) ON DELETE RESTRICT,
    codigo_motivo VARCHAR(2) NOT NULL,
    descripcion_motivo VARCHAR(500) NOT NULL,
    fecha_inicio TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    fecha_fin TIMESTAMPTZ,
    estado VARCHAR(20) NOT NULL DEFAULT 'Pendiente',
    sello_recepcion_contingencia VARCHAR(60),
    mensaje_respuesta VARCHAR(2000),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_felsv_cont_tenant_id ON felsv.eventos_contingencia (tenant_id);
CREATE INDEX IF NOT EXISTS ix_felsv_cont_estado ON felsv.eventos_contingencia (estado);

CREATE TABLE IF NOT EXISTS felsv.dtes (
    id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES felsv.tenants(id) ON DELETE RESTRICT,
    tipo_dte VARCHAR(2) NOT NULL,
    numero_control VARCHAR(50),
    codigo_generacion VARCHAR(36) NOT NULL UNIQUE,
    fecha_emision TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    monto_total NUMERIC(18, 2) NOT NULL,
    receptor_documento VARCHAR(50) NOT NULL DEFAULT '',
    receptor_nombre VARCHAR(250) NOT NULL DEFAULT '',
    estado VARCHAR(30) NOT NULL DEFAULT 'Creado',
    dte_json_original TEXT NOT NULL,
    dte_jws_firmado TEXT,
    sello_recepcion VARCHAR(60),
    fecha_recepcion TIMESTAMPTZ,
    mensaje_respuesta TEXT,
    es_contingencia BOOLEAN NOT NULL DEFAULT FALSE,
    contingencia_id UUID REFERENCES felsv.eventos_contingencia(id) ON DELETE RESTRICT,
    email_destinatario VARCHAR(254),
    email_enviado_at TIMESTAMPTZ,
    email_error TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_felsv_dtes_tenant_id ON felsv.dtes (tenant_id);
CREATE INDEX IF NOT EXISTS ix_felsv_dtes_cod_gen ON felsv.dtes (codigo_generacion);
CREATE INDEX IF NOT EXISTS ix_felsv_dtes_contingencia_id ON felsv.dtes (contingencia_id);
CREATE INDEX IF NOT EXISTS ix_felsv_dtes_tenant_estado ON felsv.dtes (tenant_id, estado);

CREATE TABLE IF NOT EXISTS felsv.eventos_invalidacion (
    id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES felsv.tenants(id) ON DELETE RESTRICT,
    dte_id UUID NOT NULL REFERENCES felsv.dtes(id) ON DELETE RESTRICT,
    tipo_anulacion INTEGER NOT NULL,
    motivo_anulacion VARCHAR(250) NOT NULL,
    nombre_responsable VARCHAR(100) NOT NULL,
    tip_doc_responsable VARCHAR(2) NOT NULL,
    num_doc_responsable VARCHAR(20) NOT NULL,
    nombre_solicita VARCHAR(100) NOT NULL,
    tip_doc_solicita VARCHAR(2) NOT NULL,
    num_doc_solicita VARCHAR(20) NOT NULL,
    estado VARCHAR(20) NOT NULL DEFAULT 'Pendiente',
    sello_recepcion_anulacion VARCHAR(60),
    codigo_generacion_anulacion VARCHAR(36),
    invalidation_json_original TEXT,
    invalidation_jws_firmado TEXT,
    mensaje_respuesta TEXT,
    codigo_generacion_r VARCHAR(36),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_felsv_inv_tenant_id ON felsv.eventos_invalidacion (tenant_id);
CREATE INDEX IF NOT EXISTS ix_felsv_inv_dte_id ON felsv.eventos_invalidacion (dte_id);

-- Actualizaciones idempotentes DTE 2.0 (si las tablas ya existían previamente)
ALTER TABLE felsv.tenants ADD COLUMN IF NOT EXISTS cat_distrito VARCHAR(2);
ALTER TABLE felsv.dtes ALTER COLUMN numero_control DROP NOT NULL;
ALTER TABLE felsv.dtes ADD COLUMN IF NOT EXISTS email_destinatario VARCHAR(254);
ALTER TABLE felsv.dtes ADD COLUMN IF NOT EXISTS email_enviado_at TIMESTAMPTZ;
ALTER TABLE felsv.dtes ADD COLUMN IF NOT EXISTS email_error TEXT;

-- Esquema aislado para el Portal SaaS Django (usuarios, sesiones y perfiles RBAC)
CREATE SCHEMA IF NOT EXISTS felsv_portal;
