# FEL-SV Cloud Platform (FastAPI + Django + PostgreSQL + Celery)

> **Versión:** 2.0.0  
> **Normativa:** Ministerio de Hacienda de El Salvador — Facturación Electrónica (Esquemas v1 / v2 / v3 / v4)  
> **Stack:** Python 3.12+ · FastAPI · SQLAlchemy 2.0 Async · Alembic · PostgreSQL 16 · Celery + Redis · Django 5 · Docker Compose

Plataforma multitenant de **Facturación Electrónica para El Salvador** diseñada para **comercialización dual**:

1. **Canal API-as-a-Service (B2B / POS / ERPs externos):** Clientes con software propio consumen directamente el motor **FastAPI** vía REST (`X-Tenant-Id` + `X-API-Key` opcional).
2. **Canal Portal SaaS Web (Django):** Clientes finales sin sistema propio inician sesión en el portal **Django** con su cuenta aislada a su empresa para emitir DTEs, gestionar contingencias, invalidar documentos y descargar PDFs/Tickets/JSON.

---

## Estructura del Repositorio

```text
fel_sv/
├── backend/                     # Motor Core FEL en FastAPI (única fuente de verdad fiscal)
│   ├── alembic/                 # Migraciones versionadas de PostgreSQL
│   ├── app/
│   │   ├── api/routes/          # /api/Tenants, /api/Dtes, /api/Contingency, /api/Invalidation
│   │   ├── core/                # Config, DB async/sync, AES-256-GCM, Timezone SV, Dependencies
│   │   ├── models/              # SQLAlchemy 2.0 (Tenant, Dte, EventoContingencia, EventoInvalidacion)
│   │   ├── schemas/             # Pydantic v2 camelCase (100% compatible con contrato POS)
│   │   ├── services/            # Geocodes (262 distritos), DTE Builder, JWS RS512 Signer, MH Client, ReportLab PDF/QR
│   │   └── workers/             # Celery + Redis (cola distribuida de contingencias con lock Redis)
│   └── tests/                   # Suite automatizada Pytest (criptografía, firmado, DTEs, workflows)
├── frontend/                    # Portal SaaS y Consola SuperAdmin en Django 5
│   ├── felsv_portal/            # Configuración Django (BD independiente para auth/roles)
│   └── portal/                  # Roles (SuperAdmin / Cliente SaaS), Cliente HTTP a FastAPI, Templates y Tests
├── infra/postgres/              # Script de inicialización dual de bases de datos (felsv_core + felsv_portal)
├── docs/                        # Documentación estándar completa
│   ├── ARQUITECTURA.md
│   ├── MANUAL_INTEGRACION_POS.md
│   ├── MANUAL_PORTAL_DJANGO.md
│   └── MANUAL_DESPLIEGUE_NUBE.md
├── docker-compose.yml           # Orquestación completa: Postgres, Redis, FastAPI, Celery Worker/Beat y Django
└── .env.example                 # Plantilla de variables de entorno
```

---

## Inicio Rápido con Docker Compose

```bash
# 1. Copiar variables de entorno y editar claves secretas
cp .env.example .env

# 2. Construir y levantar toda la plataforma
docker compose up -d --build

# 3. Crear usuario SuperAdmin inicial en Django
docker compose exec frontend python manage.py createsuperuser
```

Servicios disponibles tras levantar el stack:
* **Portal Web SaaS / Admin (Django):** `http://localhost:8080`
* **API REST Motor FEL (FastAPI):** `http://localhost:8000`
* **Documentación interactiva OpenAPI (Swagger):** `http://localhost:8000/docs`
* **Healthcheck API:** `http://localhost:8000/health`

---

## Documentación Técnica Estándar

| Documento | Contenido |
|---|---|
| [docs/ARQUITECTURA.md](docs/ARQUITECTURA.md) | Diseño del sistema, modelo dual B2B + SaaS, diagrama de componentes, criptografía AES-GCM/JWS y modelo de datos PostgreSQL. |
| [docs/MANUAL_INTEGRACION_POS.md](docs/MANUAL_INTEGRACION_POS.md) | Contrato REST completo para integradores POS/ERP, estructuras JSON de los 8 DTEs, contingencia, invalidación y ejemplos. |
| [docs/MANUAL_PORTAL_DJANGO.md](docs/MANUAL_PORTAL_DJANGO.md) | Guía de operación del Portal Web Django: alta de empresas, creación de clientes SaaS, emisión, contingencias y anulaciones. |
| [docs/MANUAL_DESPLIEGUE_NUBE.md](docs/MANUAL_DESPLIEGUE_NUBE.md) | Guía de despliegue productivo en nube (VPS/Docker/Cloud), PostgreSQL, Redis, SSL/Nginx, paso a Producción MH (`01`) y respaldos. |
