"""Run Granian with the container's static and media directories."""

import os

from django.conf import settings


def main():
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "photoblog.container_settings")
    command = [
        "granian",
        "--interface",
        "wsgi",
        "--host",
        "0.0.0.0",  # noqa: S104
        "--port",
        "8000",
        "--no-ws",
        "--access-log",
        "--static-path-expires",
        "86400",
        "--static-path-route",
        "/static",
        "--static-path-mount",
        str(settings.STATIC_ROOT),
        "--static-path-route",
        "/media",
        "--static-path-mount",
        str(settings.MEDIA_ROOT),
        "photoblog.wsgi:application",
    ]
    os.execvp(command[0], command)  # noqa: S606


if __name__ == "__main__":
    main()
