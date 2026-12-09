import os
from pathlib import Path

import dj_database_url
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR.parent / ".env")

SECRET_KEY = os.getenv(
    "DJANGO_SECRET_KEY",
    "django-insecure-felsv-dev-only-replace-in-production-50chars",
)
DEBUG = os.getenv("DJANGO_DEBUG", "True").lower() in ("true", "1", "yes")
ALLOWED_HOSTS = [
    h.strip()
    for h in os.getenv("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,testserver").split(",")
    if h.strip()
]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "portal.apps.PortalConfig",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "felsv_portal.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "portal.context_processors.portal_context",
            ],
        },
    },
]

WSGI_APPLICATION = "felsv_portal.wsgi.application"
ASGI_APPLICATION = "felsv_portal.asgi.application"

# Base de datos independiente del motor FastAPI (PostgreSQL en nube / SQLite en dev/tests sin PG)
DJANGO_DATABASE_URL = os.getenv("DJANGO_DATABASE_URL", "")
DJANGO_DB_SCHEMA = os.getenv("DJANGO_DB_SCHEMA", "").strip()
DJANGO_SERVERLESS_MODE = os.getenv("DJANGO_SERVERLESS_MODE", "false").lower() in ("true", "1", "yes")

if DJANGO_DATABASE_URL:
    db_cfg = dj_database_url.parse(
        DJANGO_DATABASE_URL,
        conn_max_age=0 if DJANGO_SERVERLESS_MODE else 600,
        conn_health_checks=True,
    )
    if DJANGO_SERVERLESS_MODE:
        db_cfg["DISABLE_SERVER_SIDE_CURSORS"] = True
    if DJANGO_DB_SCHEMA:
        db_cfg.setdefault("OPTIONS", {})
        db_cfg["OPTIONS"]["options"] = f"-c search_path={DJANGO_DB_SCHEMA},public"
    DATABASES = {"default": db_cfg}
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
]

LANGUAGE_CODE = "es-sv"
TIME_ZONE = "America/El_Salvador"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LOGIN_URL = "/login/"
LOGIN_REDIRECT_URL = "/"
LOGOUT_REDIRECT_URL = "/login/"

# Conexión desacoplada al motor FastAPI
FASTAPI_BASE_URL = os.getenv("FASTAPI_BASE_URL", "http://localhost:8000").rstrip("/")
INTERNAL_SERVICE_SECRET = os.getenv(
    "INTERNAL_SERVICE_SECRET", "change-me-internal-secret-for-django"
)

# Seguridad fail-fast y endurecimiento de cookies en producción (DJANGO_DEBUG=False)
if not DEBUG:
    if SECRET_KEY.startswith("django-insecure-") or len(SECRET_KEY) < 32:
        raise RuntimeError(
            "Seguridad: configure un DJANGO_SECRET_KEY robusto (>=32 chars) cuando DJANGO_DEBUG=False."
        )
    if "change-me" in INTERNAL_SERVICE_SECRET.lower() or len(INTERNAL_SERVICE_SECRET) < 24:
        raise RuntimeError(
            "Seguridad: configure un INTERNAL_SERVICE_SECRET robusto (>=24 chars) cuando DJANGO_DEBUG=False."
        )
    SESSION_COOKIE_HTTPONLY = True
    CSRF_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    CSRF_COOKIE_SAMESITE = "Lax"
    SECURE_CONTENT_TYPE_NOSNIFF = True
    X_FRAME_OPTIONS = "DENY"
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    if os.getenv("VERCEL") or os.getenv("DJANGO_SECURE_COOKIES", "").lower() in ("true", "1"):
        SESSION_COOKIE_SECURE = True
        CSRF_COOKIE_SECURE = True

_csrf_origins_raw = os.getenv("DJANGO_CSRF_TRUSTED_ORIGINS", "").strip()
if _csrf_origins_raw:
    CSRF_TRUSTED_ORIGINS = [o.strip() for o in _csrf_origins_raw.split(",") if o.strip()]
elif os.getenv("VERCEL"):
    CSRF_TRUSTED_ORIGINS = ["https://*.vercel.app"]
