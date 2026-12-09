# Manual de Despliegue en Nube y Operación Productiva (FEL-SV v2.0)

Esta guía documenta el despliegue profesional de la plataforma **FastAPI + Django + PostgreSQL 16 + Redis + Celery** en servidores Linux en la nube (AWS EC2, DigitalOcean Droplet, Azure VM, Hetzner, Railway o Kubernetes).

---

## 1. Requisitos del Servidor en la Nube

* **Sistema Operativo:** Ubuntu 22.04 / 24.04 LTS o Debian 12.
* **Recursos mínimos recomendados (hasta ~50 empresas activas):**
  * 2 vCPU · 4 GB RAM · 40 GB SSD NVMe.
* **Software base:** Docker Engine 24+ y Docker Compose v2 (`docker compose`).
* **Red / DNS:**
  * Dominio propio con registros A apuntando a la IP pública del servidor:
    * `portal.tudominio.com` → Portal SaaS Django (`:8080` interno)
    * `api.tudominio.com` → Motor API FastAPI (`:8000` interno)
  * Puertos públicos abiertos en firewall: únicamente `80` (HTTP redirect) y `443` (HTTPS TLS). **Nunca exponer públicamente los puertos `5432` (PostgreSQL) ni `6379` (Redis).**

---

## 2. Configuración Segura de Variables de Entorno (`.env`)

1. Copiar la plantilla:
   ```bash
   cp .env.example .env
   ```
2. Generar llaves criptográficas fuertes para producción:
   ```bash
   # Llave maestra AES-256-GCM (64 hex chars — ¡RESPALDAR EN UN GESTOR DE SECRETOS!)
   python3 -c "import secrets; print(secrets.token_hex(32))"

   # Django SECRET_KEY
   python3 -c "import secrets; print(secrets.token_urlsafe(50))"

   # Secreto interno Django <-> FastAPI
   python3 -c "import secrets; print(secrets.token_urlsafe(32))"
   ```
3. Configurar `.env` con:
   * `ENVIRONMENT=production`
   * `DJANGO_DEBUG=False`
   * `DJANGO_ALLOWED_HOSTS=portal.tudominio.com`
   * `CORS_ORIGINS=https://portal.tudominio.com`
   * `REQUIRE_API_KEY=true` *(activar cuando se comercialice la API a POS externos en internet)*

> **ADVERTENCIA CRÍTICA SOBRE `MASTER_ENCRYPTION_KEY`:** Todos los certificados digitales y contraseñas del MH están cifrados con esta llave. Si se pierde, no será posible descifrar las credenciales almacenadas y deberán volver a cargarse los certificados de los clientes.

---

## 3. Despliegue con Docker Compose

```bash
# Construir e iniciar los 6 servicios (postgres, redis, backend, celery_worker, celery_beat, frontend)
docker compose up -d --build

# Verificar estado saludable de contenedores
docker compose ps

# Verificar logs de migraciones Alembic y arranque FastAPI/Celery
docker compose logs -f backend celery_worker celery_beat

# Crear usuario SuperAdmin del portal Django (una sola vez)
docker compose exec frontend python manage.py createsuperuser
```

---

## 4. Proxy Inverso HTTPS con Nginx + Certbot (Let's Encrypt)

Ejemplo de configuración recomendada en `/etc/nginx/sites-available/felsv.conf`:

```nginx
server {
    listen 80;
    server_name api.tudominio.com;
    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 60s;
    }
}

server {
    listen 80;
    server_name portal.tudominio.com;
    client_max_body_size 10M;
    location / {
        proxy_pass http://127.0.0.1:8080;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

Activar HTTPS gratuito con Certbot:
```bash
sudo certbot --nginx -d api.tudominio.com -d portal.tudominio.com
```

---

## 5. Paso de Ambiente de Pruebas (`00`) a Producción MH (`01`)

El cambio de ambiente es **por empresa (Tenant)**, permitiendo tener clientes en homologación y otros ya facturando en vivo simultáneamente:

1. Completar las pruebas obligatorias exigidas por el Ministerio de Hacienda en ambiente `00` (`apitest.dtes.mh.gob.sv`).
2. Obtener el certificado de firma y la clave API de **Producción** en el portal del MH.
3. En el Portal Django (como SuperAdmin), ir a **Empresas → Editar Empresa**:
   * Cambiar **Ambiente MH** a **`01 - Producción (MH)`**.
   * Cargar el nuevo certificado de producción, su contraseña privada y la nueva Clave API de producción.
4. FastAPI apuntará automáticamente a `https://api.dtes.mh.gob.sv` para ese inquilino.

---

## 6. Respaldos y Política de Retención de Datos

### Respaldo Diario de PostgreSQL (Cron)
```bash
# Respaldar ambas bases de datos (motor FEL + portal SaaS)
docker compose exec -T postgres pg_dump -U felsv_user felsv_core | gzip > /backups/felsv_core_$(date +%F).sql.gz
docker compose exec -T postgres pg_dump -U felsv_user felsv_portal | gzip > /backups/felsv_portal_$(date +%F).sql.gz
```

### Política de Retención Ligera (Opcional para Clientes `API_ONLY`)
Si deseas que los clientes `API_ONLY` resguarden su histórico a largo plazo en sus propios POS/ERPs y mantener `felsv_core` ligera, puedes programar una limpieza periódica de DTEs finalizados mayores a 90 días (excluyendo clientes `SAAS_WEB` que sí dependen del historial web):

```sql
DELETE FROM dtes d
USING tenants t
WHERE d.tenant_id = t.id
  AND t.canal_comercial = 'API_ONLY'
  AND d.estado IN ('Transmitido', 'Invalidado')
  AND d.created_at < NOW() - INTERVAL '90 days';
```

---

## 7. Ejecución Local de Desarrollo y Pruebas (Sin Docker)

```bash
# 1. Crear entorno virtual e instalar dependencias
python -m venv .venv
.venv\Scripts\activate   # En Linux/Mac: source .venv/bin/activate
pip install -r backend/requirements.txt -r frontend/requirements.txt

# 2. Ejecutar suite de pruebas FastAPI (Pytest)
cd backend && pytest -v

# 3. Ejecutar suite de pruebas Django
cd ../frontend && python manage.py test -v 2
```

---

## 8. Despliegue Serverless en Vercel + Supabase Free (Modo Ferretería / POS C# Local — \$0/mes)

Esta modalidad permite entregar a un cliente individual (por ejemplo, una ferretería con su **PDV local en C#**) una instancia **propia, aislada y gratuita** desplegando **únicamente `backend/` (FastAPI)** en **Vercel** conectado a la **misma base de datos PostgreSQL de Supabase** del cliente.

### Paso 1 — Crear el esquema aislado `felsv` en Supabase
Para no mezclar las tablas de Facturación Electrónica con las tablas del inventario/ventas del PDV (`public`):
1. Ingresar al panel de **Supabase → SQL Editor → New Query**.
2. Copiar y ejecutar el script completo [infra/supabase/setup_felsv_schema.sql](../infra/supabase/setup_felsv_schema.sql).
3. Verificar en **Database → Tables** que ahora existe el esquema **`felsv`** con las 4 tablas: `tenants`, `dtes`, `eventos_contingencia`, `eventos_invalidacion`.

### Paso 2 — Obtener la cadena de conexión correcta (Transaction Pooler)
> **MUY IMPORTANTE:** En Vercel Serverless **NO** uses la conexión directa del puerto `5432`, ya que agota el límite de conexiones del plan gratuito de Supabase.

1. En **Supabase → Connect → Connection String**, seleccionar **Transaction pooler** (puerto **`6543`**).
2. Copiar la URL (ejemplo):
   ```text
   postgresql://postgres.<PROJECT_REF>:<PASSWORD>@aws-0-us-east-1.pooler.supabase.com:6543/postgres
   ```
   *(El motor FastAPI convierte automáticamente `postgresql://` a `postgresql+asyncpg://`, desactiva `statement_cache_size` y activa `NullPool` para compatibilidad total con Supavisor).*

### Paso 3 — Configurar el Proyecto en Vercel
1. Crear un proyecto nuevo en Vercel importando este repositorio.
2. En **Settings → General → Root Directory**, seleccionar **`backend`**.
3. En **Settings → Build & Development Settings → Install Command**, configurar:
   ```bash
   pip install -r requirements-vercel.txt
   ```
   *(Instala solo las librerías livianas de serverless sin Celery, Redis ni Pytest).*
4. En **Settings → Environment Variables**, agregar:

| Variable | Valor Recomendado |
|---|---|
| `ENVIRONMENT` | `production` *(deshabilita `/docs`, `/redoc` y activa fail-fast de secretos)* |
| `SERVERLESS_MODE` | `true` |
| `DB_SCHEMA` | `felsv` |
| `DATABASE_URL` | `postgresql://postgres.<REF>:<PWD>@...pooler.supabase.com:6543/postgres` |
| `MASTER_ENCRYPTION_KEY` | Llave aleatoria de 64 caracteres hexadecimales (respaldar en lugar seguro) |
| `INTERNAL_SERVICE_SECRET` | Secreto aleatorio fuerte (≥ 32 chars) exigido en `X-Internal-Service-Secret` para `/api/Tenants` |
| `CRON_SECRET` | Secreto aleatorio fuerte para el endpoint `/api/Contingency/process` |
| `CONTINGENCY_BATCH_LIMIT` | `10` |
| `FIRMADOR_ENABLED` | `false` *(usa firmado RSA-SHA512 nativo sin necesitar servidor Java)* |
| `REQUIRE_API_KEY` | `true` *(recomendado en producción para exigir `X-API-Key` al PDV C#)* |
| `EMAIL_ENABLED` | `true` *(entrega automática obligatoria de `.json` + `.pdf` al cliente, Sec. 11 Normativa v2.0)* |
| `EMAIL_PROVIDER` | `resend` *(recomendado en Vercel: plan gratis 3,000 correos/mes)* o `smtp` *(Gmail App Password / Zoho / cPanel)* |
| `EMAIL_FROM` | `facturacion@tudominio.sv` *(remitente verificado en Resend o cuenta SMTP)* |
| `RESEND_API_KEY` | Llave `re_...` si usas `resend` *(o `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD` si usas `smtp`)* |
| `PUBLIC_BASE_URL` | `https://<tu-proyecto>.vercel.app` *(para enlaces seguros HMAC de descarga a clientes sin correo)* |

### Paso 4 — Desplegar y Probar
1. Desplegar el proyecto en Vercel (asegurando que **Root Directory = `backend`** para que solo suba FastAPI y sus esquemas oficiales `app/schemas_mh/`, sin subir `docs/` ni `frontend/`).
2. Verificar salud en:
   * `https://<tu-proyecto>.vercel.app/health` *(en producción `/docs` permanece deshabilitado por seguridad)*.
3. Registrar la ferretería mediante `POST /api/Tenants` (desde Postman o script enviando el header `X-Internal-Service-Secret: <TU_SECRETO>`), generar su llave comercial con `POST /api/Tenants/{tenantId}/api-key` y configurar `X-Tenant-Id` + `X-API-Key` en el PDV C#.

### Paso 5 — Contingencias y Prevención de Pausa en Supabase Free
* En `SERVERLESS_MODE=true`:
  * El token JWT del MH (23h) se guarda cifrado en `felsv.tenants.mh_token_encrypted` para sobrevivir los *cold starts* de Vercel sin Redis.
  * Al cerrar una contingencia (`POST /api/Contingency/stop`), FastAPI transmite el evento y los DTEs pendientes inmediatamente (en lotes de hasta `CONTINGENCY_BATCH_LIMIT`).
  * El cron configurado en `backend/vercel.json` llama diariamente a `GET /api/Contingency/process` con `Authorization: Bearer <CRON_SECRET>`, lo que reintenta contingencias pendientes y además mantiene activa la base gratuita de Supabase para evitar la pausa automática por 7 días de inactividad.
  * Si necesitas reintentos automáticos cada 5 minutos en plan Vercel Hobby (gratuito), puedes crear una tarea gratuita en **cron-job.org** llamando a `POST https://<tu-proyecto>.vercel.app/api/Contingency/process` con el header `X-Cron-Secret: <CRON_SECRET>`.

