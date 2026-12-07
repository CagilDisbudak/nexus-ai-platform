"""Django settings for the NexusAI control plane, derived from the validated configuration."""

from __future__ import annotations

from pathlib import Path

from nexus_control.common.logging import configure_logging
from nexus_control.config import get_settings

CONFIG = get_settings()
BASE_DIR = Path(__file__).resolve().parent

SECRET_KEY = CONFIG.effective_secret_key
DEBUG = CONFIG.debug
ALLOWED_HOSTS = CONFIG.allowed_hosts

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.postgres",
    "django.contrib.staticfiles",
    "corsheaders",
    "rest_framework",
    "drf_spectacular",
    "drf_spectacular_sidecar",
    "nexus_control.common",
    "nexus_control.accounts",
    "nexus_control.tenancy",
    "nexus_control.iam",
    "nexus_control.audit",
    "nexus_control.approvals",
    "nexus_control.workflows",
    "nexus_control.events",
]

MIDDLEWARE = [
    "nexus_control.common.middleware.CorrelationIdMiddleware",
    "nexus_control.common.middleware.RequestSizeLimitMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "nexus_control.common.middleware.AccessLogMiddleware",
    "nexus_control.common.metrics.MetricsMiddleware",
]

ROOT_URLCONF = "nexus_control.urls"
WSGI_APPLICATION = "nexus_control.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {"context_processors": ["django.template.context_processors.request"]},
    }
]

_db = CONFIG.database
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": _db.name,
        "USER": _db.user,
        "PASSWORD": _db.password,
        "HOST": _db.host,
        "PORT": _db.port,
        "CONN_MAX_AGE": CONFIG.database_conn_max_age,
        "CONN_HEALTH_CHECKS": True,
        "OPTIONS": {"application_name": "nexus-control-plane"},
        "TEST": {"NAME": f"test_{_db.name}"},
    }
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

if CONFIG.redis_url is not None:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.redis.RedisCache",
            "LOCATION": CONFIG.redis_url.get_secret_value(),
            "KEY_PREFIX": "nexus:control",
            "TIMEOUT": 300,
        }
    }
else:
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}

AUTH_USER_MODEL = "accounts.User"
# Argon2id with OWASP parameters; hashes with other parameters are upgraded transparently at login.
PASSWORD_HASHERS = ["nexus_control.accounts.hashers.NexusArgon2PasswordHasher"]
AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
        "OPTIONS": {"user_attributes": ("email", "display_name")},
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 12},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = False
USE_TZ = True

STATIC_URL = "/api/static/"
STATIC_ROOT = CONFIG.static_root
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    # Hashed, compressed assets require `collectstatic` (done in the container build); development and
    # tests serve the API documentation assets directly from installed apps.
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"
        if CONFIG.is_production
        else "django.contrib.staticfiles.storage.StaticFilesStorage"
    },
}
WHITENOISE_USE_FINDERS = not CONFIG.is_production

# --- HTTP security -----------------------------------------------------------------------------
DATA_UPLOAD_MAX_MEMORY_SIZE = CONFIG.max_request_bytes
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "no-referrer"
SECURE_CROSS_ORIGIN_OPENER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
SECURE_SSL_REDIRECT = CONFIG.secure_ssl_redirect
SECURE_REDIRECT_EXEMPT = [r"^health/"]
if CONFIG.trusted_proxy_count > 0:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
if CONFIG.is_production:
    SECURE_HSTS_SECONDS = 31_536_000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True

CORS_ALLOWED_ORIGINS = CONFIG.cors_allowed_origins
CORS_ALLOW_CREDENTIALS = bool(CONFIG.cors_allowed_origins)
CORS_URLS_REGEX = r"^/api/.*$"
CORS_EXPOSE_HEADERS = ["X-Request-ID", "Retry-After"]

# --- Django REST Framework ---------------------------------------------------------------------
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "nexus_control.iam.authentication.APIKeyAuthentication",
        "nexus_control.accounts.authentication.AccessTokenAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_THROTTLE_CLASSES": [
        "nexus_control.common.throttling.PrincipalRateThrottle",
        "nexus_control.common.throttling.AnonymousRateThrottle",
    ],
    "DEFAULT_THROTTLE_RATES": {
        "login_ip": CONFIG.throttle_login_ip,
        "login_email": CONFIG.throttle_login_email,
        "register": CONFIG.throttle_register,
        "refresh": CONFIG.throttle_refresh,
        "user": CONFIG.throttle_user,
        "anon": CONFIG.throttle_anon,
    },
    "DEFAULT_PAGINATION_CLASS": "nexus_control.common.pagination.StandardLimitOffsetPagination",
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "EXCEPTION_HANDLER": "nexus_control.common.exceptions.problem_details_exception_handler",
    "NUM_PROXIES": CONFIG.trusted_proxy_count,
}

SPECTACULAR_SETTINGS = {
    "TITLE": "NexusAI Control Plane API",
    "DESCRIPTION": (
        "Identity, tenancy, access control, and audit APIs of the NexusAI platform. "
        "Errors use RFC 9457 problem details (application/problem+json)."
    ),
    "VERSION": "0.1.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "SCHEMA_PATH_PREFIX": r"/api/v1",
    "COMPONENT_SPLIT_REQUEST": True,
    "SWAGGER_UI_DIST": "SIDECAR",
    "SWAGGER_UI_FAVICON_HREF": "SIDECAR",
    "REDOC_DIST": "SIDECAR",
    "ENUM_NAME_OVERRIDES": {
        # Organizations and memberships share the same lifecycle choices (active, suspended).
        "LifecycleStatusEnum": "nexus_control.tenancy.models.Organization.Status",
        "APIKeyStatusEnum": ["active", "expired", "revoked"],
        "ServiceAccountStatusEnum": ["active", "disabled"],
        "InvitationStatusEnum": "nexus_control.tenancy.models.Invitation.Status",
        "ApprovalStatusEnum": "nexus_control.approvals.models.ApprovalStatus",
        "RiskCategoryEnum": "nexus_control.approvals.models.RiskCategory",
        "ApprovalDecisionKindEnum": "nexus_control.approvals.models.DecisionKind",
        "ApprovalActorTypeEnum": "nexus_control.approvals.models.DecisionActorType",
        "SystemHealthStatusEnum": ["up", "degraded", "down"],
    },
    "POSTPROCESSING_HOOKS": ["drf_spectacular.hooks.postprocess_schema_enums"],
}

LOGGING_CONFIG = None  # logging is configured by configure_logging() below
configure_logging(level=CONFIG.log_level, fmt=CONFIG.log_format)

APPEND_SLASH = False
