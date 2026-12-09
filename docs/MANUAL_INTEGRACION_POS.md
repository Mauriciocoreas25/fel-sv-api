# Manual Técnico de Integración API POS / ERP (FEL-SV — Normativa DTE 2.0)

> **Versión API:** 2.1 (Normativa de Cumplimiento DTE **Versión 2.0** + Manual Técnico v2.0 del MH El Salvador)  
> **Validación integrada:** Todos los JSON generados se validan automáticamente contra los **15 JSON Schemas oficiales del MH** (`backend/app/schemas_mh/`) antes de firmarse en JWS (`RS512`).  
> **Audiencia:** Desarrolladores de Puntos de Venta (C# Windows Forms, Web, Móvil, ERPs).

---

## 1. Conexión, Base URL y Encabezados de Seguridad

* **Desarrollo local:** `http://localhost:8000`
* **Producción (TLS 1.2+ obligatorio):** `https://api.tudominio.com` o `https://<proyecto>.vercel.app`
* **Swagger / OpenAPI:** `GET /docs` *(habilitado solo en `development`; deshabilitado automáticamente en `ENVIRONMENT=production`)*
* **Healthcheck:** `GET /health`

### Encabezados HTTP
| Header | Obligatorio | Descripción |
|---|---|---|
| `Content-Type` | Sí | `application/json` |
| `X-Internal-Service-Secret` | Sí en `/api/Tenants` | Secreto administrativo del servidor para registrar/editar emisores y rotar API Keys. |
| `X-Tenant-Id` | Sí en `/api/Dtes`, `/api/Events`, `/api/Contingency`, `/api/Invalidation` | UUID de la empresa emisora registrada en `tenants`. |
| `X-API-Key` | Sí cuando `REQUIRE_API_KEY=true` *(recomendado en producción)* | Llave comercial generada con `POST /api/Tenants/{id}/api-key`. |

---

## 2. Catálogo de Endpoints REST

### 2.1 Administración de Emisores (`/api/Tenants`) — Requiere `X-Internal-Service-Secret`
| Método | Ruta | Descripción |
|---|---|---|
| `GET` | `/api/Tenants` | Lista todas las empresas registradas (sin exponer credenciales). |
| `GET` | `/api/Tenants/{tenantId}` | Obtiene el detalle de un emisor. |
| `POST` | `/api/Tenants` | Registra un emisor, valida criptográficamente el certificado (≤ 256 KB) y cifra credenciales con AES-256-GCM. |
| `PUT` | `/api/Tenants/{tenantId}` | Actualiza datos fiscales (`catDistrito`, etc.) y opcionalmente rota certificado/claves. |
| `POST` | `/api/Tenants/{tenantId}/api-key` | Genera/rota la `X-API-Key` comercial para integración POS externa. |
| `DELETE` | `/api/Tenants/{tenantId}` | Elimina el emisor y sus registros asociados. |

### 2.2 Emisión, Consulta y Representación Gráfica (`/api/Dtes`)
| Método | Ruta | Descripción |
|---|---|---|
| `POST` | `/api/Dtes/emit` | Construye JSON DTE 2.0, valida contra JSON Schema oficial MH, firma JWS (`RS512`) y transmite a `/fesv/recepciondte` (o encola si hay contingencia activa). |
| `POST` | `/api/Dtes/consult` | Consulta en tiempo real el estado y Sello de Recepción ante MH (`/fesv/recepcion/consultadte`, Manual Técnico v2.0 Sec. 4.3.1). |
| `GET` | `/api/Dtes` | Lista todos los DTEs/Eventos del `X-Tenant-Id` ordenados por fecha descendente. |
| `GET` | `/api/Dtes/{dteId}/pdf` | Descarga representación gráfica **PDF A4** con QR oficial del MH *(validado por propietario `tenant_id`)*. |
| `GET` | `/api/Dtes/{dteId}/ticket` | Descarga representación gráfica **Ticket térmico 80mm** con QR *(validado por propietario)*. |
| `GET` | `/api/Dtes/{dteId}/json` | Descarga el **Archivo DTE JSON oficial** (Sec. 6.5 Manual Técnico v2.0) con `firmaElectronica` y `selloRecibido` en la raíz. |
| `POST` | `/api/Dtes/{dteId}/send-email` | Envía o reenvía manualmente el `.json` oficial y `.pdf` A4 al correo del receptor (body opcional: `{"email": "cliente@correo.sv"}`). |
| `GET` | `/api/Dtes/{dteId}/public-link` | Genera los enlaces públicos firmados HMAC (`pdfUrl`, `jsonUrl`, `ticketUrl`) para clientes que no proporcionan correo electrónico (Sec. 11 Normativa DTE 2.0). |
| `GET` | `/public/dte/{codigoGeneracion}?token=<hmac>&format=pdf\|json\|ticket` | Descarga pública de autogestión para el consumidor final (sin login, protegida por firma HMAC-SHA256). |

### 2.3 Nuevos Eventos Oficiales Normativa DTE 2.0 (`/api/Events`)
| Método | Ruta | Descripción |
|---|---|---|
| `POST` | `/api/Events/eret` | Emite y transmite un **Evento de Retorno (`tipoEvento: "18"`, v1 — `fe-eret-v1.json`)** vinculado a FE (`01`), FEX (`11`) o FSE (`14`). Soporta contingencia diferida e invalidación. |
| `POST` | `/api/Events/eop` | Emite y transmite un **Evento de Operaciones Especiales (`tipoEvento: "17"`, v1 — `fe-eop-v1.json`)** para reportar FVS (`"02"`) o Comprobantes de Control Interno (`"97"`). |
| `GET` | `/api/Events` | Lista el historial de Eventos `17` (EOP) y `18` (ERET) del emisor autenticado. |

### 2.4 Contingencia Diferida (`/api/Contingency`)
| Método | Ruta | Descripción |
|---|---|---|
| `POST` | `/api/Contingency/start` | Abre un evento de contingencia (`codigoMotivo` CAT-005 `"1"`..`"5"`, `descripcionMotivo`). |
| `GET` | `/api/Contingency/active` | Consulta si existe contingencia abierta para el tenant. |
| `POST` | `/api/Contingency/stop` | Cierra el evento y dispara la transmisión del evento v4 + lote diferido (vía Celery en Docker o inmediata en `SERVERLESS_MODE=true`). |
| `GET` | `/api/Contingency/history` | Lista el historial de eventos de contingencia del tenant. |
| `GET`/`POST` | `/api/Contingency/process` | Endpoint protegido por `CRON_SECRET` para reintentos programados en Vercel Cron / cron-job.org. |

### 2.5 Anulación / Invalidación (`/api/Invalidation`)
| Método | Ruta | Descripción |
|---|---|---|
| `POST` | `/api/Invalidation` | Genera evento de invalidación **v3** (`invalidacion-schema-v3.json`), firma JWS y transmite a `/fesv/anulardte`. Soporta DTEs y Eventos `17`/`18` (`numeroControl: null`). |

---

## 3. Reglas Automáticas DTE 2.0 del Motor FastAPI

1. **Emisor automático:** Inyectado desde la ficha del `Tenant` en PostgreSQL sin campos deprecados (`extension` y `tipoEstablecimiento` eliminados según esquemas DTE 2.0).
2. **Fecha y hora oficial:** Generadas en zona horaria `America/El_Salvador` (UTC-6).
3. **Geocodificación DTE 2.0 (`departamento`, `municipio`, `distrito`):** El POS envía `catMunicipio` de 4 dígitos (ej. `"0614"` San Salvador, `"1217"` San Miguel) y FastAPI resuelve automáticamente `(departamento, municipio, distrito)` conforme a **CAT-012 / CAT-013 / CAT-008**.
4. **Versionado oficial DTE 2.0:**
   | Código CAT-002 | Documento / Evento | Esquema Oficial | Versión |
   |---|---|---|---|
   | `01` | Factura Electrónica | `fe-f-v2.json` | **2** |
   | `03` | Comprobante de Crédito Fiscal (CCF) | `fe-ccf-v4.json` | **4** |
   | `04` | Nota de Remisión | `fe-nr-v4.json` | **4** |
   | `05` | Nota de Crédito | `fe-nc-v4.json` | **4** |
   | `06` | Nota de Débito | `fe-nd-v4.json` | **4** |
   | `07` | Comprobante de Retención | `fe-cr-v2.json` | **2** |
   | `11` | Factura de Exportación | `fe-fex-v3.json` | **3** |
   | `14` | Factura de Sujeto Excluido | `fe-fse-v2.json` | **2** |
   | `15` | Comprobante de Donación | `fe-cd-v2.json` | **2** |
   | `17` | Evento de Operaciones Especiales (EOP) | `fe-eop-v1.json` | **1** |
   | `18` | Evento de Retorno (ERET) | `fe-eret-v1.json` | **1** |
   | — | Evento de Contingencia | `contingencia-schema-v4.json` | **4** |
   | — | Evento de Invalidación | `invalidacion-schema-v3.json` | **3** |

5. **Reglas fiscales clave en DTE 2.0:**
   * **FE (`01` v2 — Aviso Mandatario DGII):** En ventas a consumidor final `< $25,000.00`, si no se proporcionan datos del receptor el motor permite emitir con `receptor: null` (sin exigir DUI, NIT ni correo).
   * **CCF (`03` v4):** Convierte `precioUni` con IVA a neto (`round(precioUni / 1.13, 6)`), genera tributo `"20"` (13%) y exige `nrc` del receptor.
   * **NC / ND (`05` / `06` v4):** Exigen `documentoRelacionado`, calculan `totalIva` (13%) en cuerpo y resumen, soportan `fusion` y `ivaRete`.
   * **Comprobante de Retención (`07` v2):** Soporta `codigoRetencionMH` (`"22"` 1%, `"C4"` 13%, `"C9"` casos especiales) y calcula `totalIva` y `totalIvaRetenido`.
   * **Factura de Exportación (`11` v3):** Incluye `documentoRelacionado`, `compraTercero`, `emisor.tipoRegimen` (CAT-033), `descuGravada`, `totalNoOnerosas` y mapea códigos CAT-031 de 2 dígitos (`"FOB"` → `"09"`).
   * **Comprobante de Donación (`15` v2):** Incluye `codDomiciliado`, `codPais`, `tipoDonacion` (CAT-026) y `valorTotal`.

---

## 4. Ejemplos de Payloads

### 4.1 Emitir DTE (`POST /api/Dtes/emit`)
```json
{
  "rawDteJson": "{\"identificacion\":{\"ambiente\":\"00\",\"tipoDte\":\"01\",\"numeroControl\":\"DTE-01-M001P001-000000000000001\",\"codigoGeneracion\":\"9B7E3E5B-0123-4ABC-8DEF-1234567890AB\"},\"receptor\":{\"tipoDocumento\":\"13\",\"numDocumento\":\"012345678\",\"nombre\":\"JUAN PEREZ\",\"direccion\":{\"catMunicipio\":\"0614\",\"texto\":\"Colonia Escalon, San Salvador\"}},\"cuerpoDocumento\":[{\"tipoItem\":1,\"codigo\":\"PROD-001\",\"descripcion\":\"Cemento Gris Bolsa\",\"cantidad\":2.0,\"uniMedida\":59,\"precioUni\":9.50}],\"resumen\":{\"condicionOperacion\":1,\"formaPago\":\"01\"}}",
  "tipoDte": "01",
  "numeroControl": "DTE-01-M001P001-000000000000001",
  "receptorDocumento": "012345678",
  "receptorNombre": "JUAN PEREZ",
  "montoTotal": 19.00
}
```

### 4.2 Emitir Evento de Retorno — ERET (`POST /api/Events/eret`)
```json
{
  "documentosRelacionados": [
    {
      "tipoDocumento": "01",
      "codigoGeneracion": "9B7E3E5B-0123-4ABC-8DEF-1234567890AB",
      "fechaEmision": "2026-12-08"
    }
  ],
  "documentoReceptor": {
    "tipoDocumento": "13",
    "numDocumento": "012345678",
    "nombre": "JUAN PEREZ",
    "correo": "cliente@correo.sv"
  },
  "items": [
    {
      "tipoItem": 1,
      "descripcion": "Devolución 1 bolsa Cemento Gris",
      "cantidad": 1,
      "precioUni": 9.50
    }
  ]
}
```

### 4.3 Emitir Evento de Operaciones Especiales — EOP (`POST /api/Events/eop`)
```json
{
  "items": [
    {
      "tipoDocumento": "02",
      "fechaEmision": "2026-12-08",
      "cantidad": 15,
      "descripcion": "Resumen diario de Facturas de Venta Simplificada",
      "docDel": "00001",
      "docAl": "00015",
      "precioUni": 3.00,
      "ventaGravada": 45.00
    }
  ]
}
```

### 4.4 Consultar Estado en MH (`POST /api/Dtes/consult`)
```json
{
  "tipoDte": "01",
  "codigoGeneracion": "9B7E3E5B-0123-4ABC-8DEF-1234567890AB"
}
```

### 4.5 Invalidación v3 (`POST /api/Invalidation`)
Plazos legales según **Cuadro 6 de la Normativa DTE 2.0**:
* **CCF (`03`), NR (`04`), NC (`05`), ND (`06`), CR (`07`), CL (`08`), DCL (`09`), CD (`15`), EOP (`17`), ERET (`18`):** dentro de los **10 primeros días hábiles del mes siguiente** al período tributario del Sello de Recepción.
* **FE (`01`), FEX (`11`), FSE (`14`):** dentro de **3 meses** desde el Sello de Recepción *(o 2 años para medicamentos perecederos)*.

```json
{
  "dteId": "5e0f6f29-0ef2-4af4-b6c8-5a84bfa76094",
  "tipoAnulacion": 2,
  "motivoAnulacion": "Rescisión total de la operación solicitada por el cliente",
  "nombreResponsable": "Carlos Perez",
  "tipDocResponsable": "36",
  "numDocResponsable": "06141203901015",
  "nombreSolicita": "JUAN PEREZ",
  "tipDocSolicita": "13",
  "numDocSolicita": "012345678",
  "codigoGeneracionR": null
}
```
