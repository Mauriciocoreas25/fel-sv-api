# Manual de Uso y Administración — Portal SaaS Django (FEL-SV DTE 2.0)

El Portal Web en **Django 5** atiende los dos perfiles comerciales de la plataforma con aislamiento estricto por inquilino (`tenant_id`) y control de roles (RBAC).

---

## 1. Roles y Aislamiento de Seguridad

| Rol | Quién lo usa | Permisos y Alcance |
|---|---|---|
| **`SUPERADMIN`** | Equipo operador / dueño de la plataforma FEL-SV | • Alta, edición y eliminación de **Empresas Emisoras (Tenants)**.<br>• Definición de modalidad comercial (`API_ONLY`, `SAAS_WEB`, `HYBRID`).<br>• Generación/rotación de **API Keys** para clientes POS.<br>• Creación de cuentas de usuario SaaS vinculadas a una empresa.<br>• Selector global de empresa activa en la barra superior. |
| **`CLIENT_ADMIN`** | Administrador de una empresa cliente SaaS (sin POS propio) | • Bloqueado estrictamente a su propia empresa (`tenant_id`).<br>• Emisión de los **9 tipos de DTE 2.0** (`01`, `03`, `04`, `05`, `06`, `07`, `11`, `14`, `15`).<br>• Emisión de **Eventos DTE 2.0** (**ERET `18`** y **EOP `17`**), gestión de contingencias e invalidaciones.<br>• Consulta en tiempo real ante MH y descarga de PDF A4, Ticket 80mm y JSON firmado. |
| **`CLIENT_OPERATOR`** | Cajero / facturador de una empresa cliente SaaS | • Bloqueado a su empresa asignada (`tenant_id`).<br>• Emisión de DTEs, consulta en MH y descarga de documentos.<br>• **Restringido (`403 Forbidden`)** para invalidar DTEs, activar/detener contingencias o emitir Eventos `17`/`18`. |

> **Protecciones de seguridad activas:**
> * Rate-limit anti fuerza bruta en `/login/` (bloqueo de 15 minutos tras 5 intentos fallidos, `HTTP 429`).
> * Límite de carga de certificados de 256 KB y validación criptográfica real en backend.
> * Comunicación interna Django → FastAPI autenticada mediante `X-Internal-Service-Secret`.
> * Verificación estricta de pertenencia de `tenant_id` (protección anti-IDOR) tanto en Django como en FastAPI.

---

## 2. Flujo de Alta de Clientes (Onboarding)

### A. Alta de un Cliente POS externo (`API_ONLY`)
1. Iniciar sesión como **SuperAdmin** en `/login/`.
2. Ir a **Empresas (Tenants) → Registrar Empresa**.
3. Completar NIT, NRC, Actividad Económica (CAT-019), Departamento/Municipio/Distrito, Ambiente (`00` Pruebas o `01` Producción), seleccionar modalidad **`Solo API`** y adjuntar el certificado `.crt`/`.p12`/`.pfx` junto con la clave privada y clave API del MH.
4. En el listado de empresas, copiar el **Tenant ID (UUID)** y pulsar **🔑 API Key** para entregar la clave al integrador POS.

### B. Alta de un Cliente SaaS Web sin POS propio (`SAAS_WEB`)
1. Registrar primero su empresa en **Empresas (Tenants)** con modalidad **`Solo Portal Web SaaS`**.
2. Ir a **Usuarios SaaS** (`/users/`).
3. Crear un usuario y contraseña, seleccionar rol **`Administrador de Empresa (SaaS)`** (o `Operador`) y elegir la empresa emisora.
4. Entregar las credenciales al cliente: solo verá y operará sobre su propia empresa.

---

## 3. Operación Diaria en el Portal

* **Dashboard (`/`):** Muestra KPIs en tiempo real (Transmitidos, Contingencia Pendiente, Rechazados, Estado Contingencia) y los últimos documentos emitidos.
* **Emitir DTE (`/dtes/emit/`):** Formulario dinámico conforme a DTE 2.0 (`01` v2, `03` v4, `04` v4, `05` v4, `06` v4, `07` v2, `11` v3, `14` v2, `15` v2):
  * `04`, `05`, `06`: despliega **Documento Relacionado**.
  * `04`: despliega **Datos de Transporte** (motorista, placa, fecha de traslado).
  * `14`: despliega **Retención ISR 10%**.
  * Si Hacienda responde `503 HACIENDA_UNAVAILABLE`, ofrece activar contingencia con un clic (solo administradores).
* **Eventos DTE 2.0 (`/events/`):** Módulo dedicado con tres pestañas:
  1. **18 · Evento de Retorno (ERET v1):** Devoluciones o reembolsos sobre FE (`01`), FEX (`11`) o FSE (`14`).
  2. **17 · Operaciones Especiales (EOP v1):** Reporte mensual de FVS (`02`) y Comprobantes de Control Interno (`97`).
  3. **🔎 Consultar DTE en MH:** Consulta en vivo contra `/fesv/recepcion/consultadte`.
* **Contingencia (`/contingency/`):** Control de ventanas offline (CAT-005), historial y transmisión automática diferida.
* **Explorador DTE (`/explorer/`):** Descarga de **PDF A4**, **Ticket 80mm** y **Archivo DTE JSON oficial** (`firmaElectronica` + `selloRecibido`), además del modal de **Invalidación v3**.
