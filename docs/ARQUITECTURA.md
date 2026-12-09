# Arquitectura del Sistema — FEL-SV Cloud Platform

## 1. Visión General y Modelo Comercial Dual

La plataforma **FEL-SV v2.0** adopta una arquitectura de **servicios desacoplados sobre Python**, diseñada para soportar dos canales comerciales sin duplicar ninguna regla tributaria del Ministerio de Hacienda (MH):

```text
   ┌───────────────────────────────┐         ┌──────────────────────────────────────┐
   │  Canal 1: POS / ERP Externos  │         │     Canal 2: Clientes SaaS Web       │
   │  (WinForms, Web, Móvil, ERP)  │         │  (Empresas sin sistema propio)       │
   └───────────────┬───────────────┘         └──────────────────┬───────────────────┘
                   │ REST + X-Tenant-Id                         │ HTTPS + Sesión Django
                   │ (+ X-API-Key opcional)                     ▼
                   │                                ┌───────────────────────────────┐
                   │                                │   Portal Web DJANGO 5         │
                   │                                │  - Login, Roles y Permisos    │
                   │                                │  - SuperAdmin vs Cliente SaaS │
                   │                                │  - BD propia: felsv_portal    │
                   │                                └──────────────┬────────────────┘
                   │                                               │ HTTP interno
                   │                                               │ (inyecta X-Tenant-Id)
                   ▼                                               ▼
   ┌────────────────────────────────────────────────────────────────────────────────┐
   │                    MOTOR CORE FEL — FASTAPI (Python Async)                     │
   │  • Validación y normalización de 8 tipos de DTE (01,03,04,05,06,11,14,15)      │
   │  • Geocodificación automática (262 distritos -> Depto / Muni / Distrito MH)    │
   │  • Cifrado en reposo AES-256-GCM con derivación HMAC-SHA256 por Tenant         │
   │  • Firma electrónica JWS RS512 (.p12/.pfx, XML <CertificadoMH> o firmador MH)  │
   │  • Gestión de tokens JWT del MH (caché 23h en Redis + reintento 401)           │
   │  • Generación de Representación Gráfica: PDF A4, Ticket 80mm y QR oficial MH   │
   └────────────────────────┬──────────────────────────────┬────────────────────────┘
                            │                              │
                            ▼                              ▼
             ┌────────────────────────────┐   ┌───────────────────────────────────┐
             │   PostgreSQL 16 (felsv_core│   │     Redis 7 + Celery Workers      │
             │  - tenants                 │   │  - Caché de Tokens JWT MH (23h)   │
             │  - dtes                    │   │  - Broker de tareas diferidas     │
             │  - eventos_contingencia    │   │  - Lock distribuido anti-duplicado│
             │  - eventos_invalidacion    │   │  - Celery Beat cada 60s           │
             └────────────────────────────┘   └─────────────────┬─────────────────┘
                                                                │
                                                                ▼
                                              ┌───────────────────────────────────┐
                                              │  Ministerio de Hacienda (MH SV)   │
                                              │  • /seguridad/auth                │
                                              │  • /fesv/recepciondte             │
                                              │  • /fesv/contingencia             │
                                              │  • /fesv/anulardte                │
                                              └───────────────────────────────────┘
```

---

## 2. Principios de Diseño

1. **Única Fuente de Verdad Fiscal (FastAPI):** Django jamás accede directamente a las tablas de `felsv_core` ni ejecuta cálculos de impuestos ni firmado JWS. Toda la normativa de Hacienda reside exclusivamente en `backend/app/services/`.
2. **Aislamiento Multitenant Estricto:**
   * En **FastAPI**, toda operación tributaria exige el encabezado `X-Tenant-Id` (UUID) y filtra consultas por `tenant_id`.
   * En **Django**, el modelo `UserTenantProfile` amarra cada usuario SaaS (`CLIENT_ADMIN` / `CLIENT_OPERATOR`) a un único `tenant_id`. La función `get_effective_tenant_id(request)` impide que un cliente suplante otro inquilino.
3. **Separación de Bases de Datos:**
   * `felsv_core`: Base transaccional exclusiva de FastAPI/Celery gestionada con **Alembic**.
   * `felsv_portal`: Base exclusiva de Django (`auth_user`, `django_session`, `portal_usertenantprofile`).
4. **Resiliencia y Consistencia de Contingencias:**
   * Ante indisponibilidad del MH (`503`/`504`/timeout), FastAPI devuelve `HTTP 503` con `errorCode: "HACIENDA_UNAVAILABLE"`.
   * Cuando un evento de contingencia se cierra (`POST /api/Contingency/stop`), se encola la tarea `process_pending_contingencies` en **Celery** (además del heartbeat cada 60 segundos de **Celery Beat**).
   * Un **lock distribuido en Redis** (`felsv:lock:process_pending_contingencies`) garantiza que aunque existan múltiples réplicas de workers en la nube, nunca se transmita un evento ni un DTE por duplicado.

---

## 3. Seguridad y Criptografía

| Capa | Mecanismo Implementado | Ubicación |
|---|---|---|
| **Certificados y Claves MH en reposo** | **AES-256-GCM** con nonce aleatorio de 12 bytes, tag de autenticación de 16 bytes y AAD = `tenant_id.bytes_le`. Llave única por tenant derivada con **HMAC-SHA256** desde `MASTER_ENCRYPTION_KEY`. | `backend/app/core/security.py` |
| **Firma Digital DTE (JWS)** | **RSASSA-PKCS1-v1_5 con SHA-512 (`RS512`)**. Soporta certificados `.p12`/`.pfx`, el formato XML propietario `<CertificadoMH>` de Hacienda (verificando el hash SHA-512 de `<clave>`) y delegación opcional al microservicio Java `dte-firmador`. | `backend/app/services/signer.py` |
| **Autenticación B2B (POS Externos)** | Preparado mediante `X-API-Key` por tenant (almacenada únicamente como hash SHA-256). Se activa con `REQUIRE_API_KEY=true`. El portal Django utiliza `X-Internal-Service-Secret`. | `backend/app/core/dependencies.py` |
| **Zona Horaria Oficial** | Todas las fechas de emisión, contingencia e invalidación se convierten explícitamente a `America/El_Salvador` (UTC-6) usando `zoneinfo` + `tzdata`, eliminando desfases UTC/AM-PM. | `backend/app/core/timezone.py` |
| **Hardening respecto a v1 (C#)** | Eliminación total del endpoint inseguro `GET /api/Tenants/debug-cert` que exponía contraseñas descifradas. | `backend/app/api/routes/tenants.py` |

---

## 4. Modelo de Datos (`felsv_core` — PostgreSQL 16)

* **`tenants`**: Datos fiscales del emisor, códigos MH (`cod_estable_mh`, `cod_punto_venta_mh`), dirección geocodificable, ambiente (`00`/`01`), modalidad comercial (`API_ONLY`, `SAAS_WEB`, `HYBRID`), credenciales cifradas y `api_key_hash`.
* **`eventos_contingencia`**: Ventana temporal (`fecha_inicio`, `fecha_fin`), motivo CAT-005 (`1..5`), descripción, estado (`Pendiente`, `Transmitido`, `Error`) y sello MH.
* **`dtes`**: Registro del documento (`tipo_dte`, `numero_control`, `codigo_generacion` único, `monto_total`, datos del receptor, `dte_json_original`, `dte_jws_firmado`, `sello_recepcion`, `estado`, vínculo opcional `contingencia_id`).
* **`eventos_invalidacion`**: Solicitudes de anulación v3 (`tipo_anulacion` CAT-024, motivo, responsable, solicitante, documento de reemplazo opcional, JWS y sello de anulación).
