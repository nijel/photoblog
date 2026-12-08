"""Settings for local development."""

import os

from .base_settings import *  # noqa: F403
from .base_settings import BASE_DIR, INSTALLED_APPS, MIDDLEWARE

SECRET_KEY = "n958sl6u@7wo-i9r5)k@22kq_4t9a*h!i%v+3ziz&ws+gae(^="
DEBUG = True
ALLOWED_HOSTS = ["bypetula.cz", "127.0.0.1", "192.168.122.20"]

INSTALLED_APPS = [*INSTALLED_APPS, "debug_toolbar"]
MIDDLEWARE = [*MIDDLEWARE, "debug_toolbar.middleware.DebugToolbarMiddleware"]
INTERNAL_IPS = ("127.0.0.1",)

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": os.path.join(BASE_DIR, "db.sqlite3"),
    },
}
