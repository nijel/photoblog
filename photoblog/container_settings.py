"""Settings for the published container."""

import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

from .base_settings import *  # noqa: F403
from .base_settings import BASE_DIR, CONTACT_EMAIL

DEBUG = False
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "").strip()
if not SECRET_KEY:
    raise ImproperlyConfigured("Set DJANGO_SECRET_KEY.")

ALLOWED_HOSTS = [
    "localhost",
    "127.0.0.1",
    *os.getenv("DJANGO_ALLOWED_HOSTS", "").split(),
]
CSRF_TRUSTED_ORIGINS = os.getenv("DJANGO_CSRF_TRUSTED_ORIGINS", "").split()
CSRF_COOKIE_SECURE = SESSION_COOKIE_SECURE = os.getenv("PHOTOBLOG_HTTPS") == "1"
if SESSION_COOKIE_SECURE:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

DATA_DIR = Path(os.getenv("PHOTOBLOG_DATA_DIR", "/data"))
MEDIA_ROOT = DATA_DIR / "media"
STATIC_ROOT = Path(BASE_DIR) / "staticfiles"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.ManifestStaticFilesStorage",
    },
}

database_engine = os.getenv("PHOTOBLOG_DB_ENGINE", "sqlite3")
if database_engine == "sqlite3":
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": DATA_DIR / "db.sqlite3",
        },
    }
elif database_engine == "postgresql":
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.environ["PHOTOBLOG_DB_NAME"],
            "USER": os.environ["PHOTOBLOG_DB_USER"],
            "PASSWORD": os.environ["PHOTOBLOG_DB_PASSWORD"],
            "HOST": os.environ["PHOTOBLOG_DB_HOST"],
            "PORT": os.getenv("PHOTOBLOG_DB_PORT", "5432"),
        },
    }
else:
    msg = f"Unsupported PHOTOBLOG_DB_ENGINE: {database_engine}"
    raise ImproperlyConfigured(msg)

RECAPTCHA_PUBLIC_KEY = os.getenv("DJANGO_RECAPTCHA_PUBLIC_KEY", "")
RECAPTCHA_PRIVATE_KEY = os.getenv("DJANGO_RECAPTCHA_PRIVATE_KEY", "")

EMAIL_TIMEOUT = 10
smtp_host = os.getenv("SMTP_HOST")
EMAIL_HOST = smtp_host or os.getenv("DJANGO_EMAIL_HOST", "")
if smtp_host:
    EMAIL_PORT = int(os.getenv("SMTP_PORT") or "587")
    EMAIL_HOST_USER = os.getenv("SMTP_USER") or CONTACT_EMAIL
    EMAIL_HOST_PASSWORD = os.getenv("SMTP_PASSWORD", "")
    if not EMAIL_HOST_PASSWORD:
        raise ImproperlyConfigured("Set SMTP_PASSWORD when using SMTP_HOST.")
    EMAIL_USE_TLS = True
    DEFAULT_FROM_EMAIL = os.getenv("SMTP_FROM_EMAIL") or f"byPeťula <{CONTACT_EMAIL}>"
elif EMAIL_HOST:
    DEFAULT_FROM_EMAIL = os.getenv("DJANGO_DEFAULT_FROM_EMAIL", "webmaster@localhost")
    EMAIL_PORT = int(os.getenv("DJANGO_EMAIL_PORT", "25"))
    EMAIL_HOST_USER = os.getenv("DJANGO_EMAIL_HOST_USER", "")
    EMAIL_HOST_PASSWORD = os.getenv("DJANGO_EMAIL_HOST_PASSWORD", "")
    EMAIL_USE_TLS = os.getenv("DJANGO_EMAIL_USE_TLS") == "1"
    EMAIL_USE_SSL = os.getenv("DJANGO_EMAIL_USE_SSL") == "1"
else:
    EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
    DEFAULT_FROM_EMAIL = CONTACT_EMAIL
