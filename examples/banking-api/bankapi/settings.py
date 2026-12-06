"""Django settings for the synthetic banking API.

Configuration comes from environment variables:

- ``BANKAPI_SECRET_KEY``: signing key. Required unless ``BANKAPI_DEBUG`` is on.
- ``BANKAPI_DEBUG``: ``1``/``true`` enables debug mode for local development only.
- ``BANKAPI_ALLOWED_HOSTS``: comma-separated host names (default ``localhost,127.0.0.1``).
- ``BANKAPI_DB_PATH``: SQLite file path (default ``<project>/db.sqlite3``).
"""

import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent


def _env_flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes", "on"}


DEBUG = _env_flag("BANKAPI_DEBUG")

# Development-only fallback, deliberately labeled as insecure. It is used only when DEBUG is on
# and BANKAPI_SECRET_KEY is unset; with DEBUG off a missing key is a configuration error.
_INSECURE_DEVELOPMENT_KEY = "insecure-bankapi-development-key-do-not-use-in-production"

SECRET_KEY = os.environ.get("BANKAPI_SECRET_KEY") or (_INSECURE_DEVELOPMENT_KEY if DEBUG else "")
if not SECRET_KEY:
    raise ImproperlyConfigured(
        "Set BANKAPI_SECRET_KEY, or BANKAPI_DEBUG=1 for local development with an insecure key."
    )

ALLOWED_HOSTS = [
    host.strip()
    for host in os.environ.get("BANKAPI_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")
    if host.strip()
]

INSTALLED_APPS = [
    "rest_framework",
    "accounts",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.common.CommonMiddleware",
]

ROOT_URLCONF = "bankapi.urls"
WSGI_APPLICATION = "bankapi.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": os.environ.get("BANKAPI_DB_PATH", str(BASE_DIR / "db.sqlite3")),
        # BEGIN IMMEDIATE serializes writers, so balance and daily-limit checks cannot interleave.
        "OPTIONS": {"transaction_mode": "IMMEDIATE"},
    }
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LANGUAGE_CODE = "en-us"
# The bank's business day (used for the daily limit) is the calendar day in this time zone.
TIME_ZONE = "UTC"
USE_I18N = False
USE_TZ = True

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["accounts.authentication.CustomerHeaderAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["accounts.permissions.IsIdentifiedCustomer"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 50,
    "EXCEPTION_HANDLER": "accounts.views.api_exception_handler",
    # The demo has no django.contrib.auth; unauthenticated requests carry no user object.
    "UNAUTHENTICATED_USER": None,
}
