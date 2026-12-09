from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import contingency, dtes, events, invalidation, public_download, tenants
from app.core.config import get_settings


def create_app() -> FastAPI:
    settings = get_settings()
    is_prod = settings.environment.strip().lower() == "production"
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description=(
            "Motor API multitenant de Facturación Electrónica de El Salvador (Ministerio de Hacienda). "
            "Soporta comercialización dual: integración directa para POS/ERPs externos y consumo desde el Portal SaaS Django."
        ),
        docs_url=None if is_prod else "/docs",
        redoc_url=None if is_prod else "/redoc",
        openapi_url=None if is_prod else "/openapi.json",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(tenants.router)
    app.include_router(dtes.router)
    app.include_router(events.router)
    app.include_router(contingency.router)
    app.include_router(invalidation.router)
    app.include_router(public_download.router)

    @app.get("/", tags=["Health"])
    async def root():
        return {
            "service": "FEL-SV API (Normativa DTE 2.0)",
            "status": "ok",
            "version": settings.app_version,
            "health": "/health",
        }

    @app.get("/health", tags=["Health"])
    async def healthcheck():
        return {
            "status": "ok",
            "service": "felsv-fastapi",
            "version": settings.app_version,
            "environment": settings.environment,
        }

    return app


app = create_app()
