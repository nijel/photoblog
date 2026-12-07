# Photoblog

A Django photo blog.

## Development

Photoblog supports the Python minor version in `.python-version`. Use
[uv](https://docs.astral.sh/uv/), which reads that pin automatically. Install
gettext and libmagic using your system package manager, then run:

```sh
uv sync --locked
uv run --locked python manage.py compilemessages -i .venv
uv run --locked python manage.py migrate
uv run --locked python manage.py runserver
uv run --locked coverage run manage.py test
uv run --locked prek run --all-files
```

Renovate proposes updates to `.python-version` and the Docker Python base
image together. CI checks the built image against the pin.

The previous optional Redis, MySQL, and Rollbar dependencies are available with
`uv sync --locked --group legacy`. Building `mysqlclient` may require MySQL
development headers and `pkg-config`.

## Containers

The image serves Django, static assets, and uploaded photos on port 8000.
Compose binds the port to loopback and runs migrations before starting the web
service. Its `state` volume holds the SQLite database and media. Both services
run as UID and GID 10001.

Set `DJANGO_SECRET_KEY` to a generated secret in the environment or an untracked
`.env` file. To build and start a local image:

```sh
docker compose build migrate
docker compose up --wait --no-build
docker compose exec web python manage.py createsuperuser
```

The site is at `http://127.0.0.1:8000`. Set `PHOTOBLOG_PORT` to change the host
port. For PostgreSQL, set `PHOTOBLOG_DB_PASSWORD` and add the override to every
Compose command:

```sh
docker compose -f compose.yml -f compose.postgresql.yml up --wait --no-build
```

The override keeps PostgreSQL data in its own volume and uses the same media
directory. It starts with a separate database. Use the SQLite profile when
importing an existing SQLite file.

### Production settings

- Put a reverse proxy in front of the loopback port and forward the original
  host. Set `DJANGO_ALLOWED_HOSTS` to the space-separated public hostnames.
  Set `DJANGO_CSRF_TRUSTED_ORIGINS` to any trusted origins that need to submit
  cross-origin requests, including their schemes.
- For HTTPS, set `PHOTOBLOG_HTTPS=1` and have the proxy overwrite
  `X-Forwarded-Proto` with the original scheme.

### Contact email

The contact form uses a honeypot and a browser-computed proof of work. Form
submission requires JavaScript and HTTPS or a localhost URL. The form provides
a direct email link if verification is unavailable. Proof reuse is checked in
Django's cache. Deployments with multiple web processes need a shared cache
for that check. Configure mail delivery through the container environment or
the untracked Compose `.env` file.

| Variable          | Purpose                                                                                                      |
| ----------------- | ------------------------------------------------------------------------------------------------------------ |
| `SMTP_HOST`       | Enables authenticated SMTP with STARTTLS.                                                                    |
| `SMTP_PORT`       | SMTP port. Defaults to 587.                                                                                  |
| `SMTP_USER`       | Login username. Defaults to the site's contact address.                                                      |
| `SMTP_PASSWORD`   | Required when `SMTP_HOST` is set.                                                                            |
| `SMTP_FROM_EMAIL` | Sender address accepted by the relay. Defaults to the site's contact address with the byPeťula display name. |

With neither `SMTP_HOST` nor `DJANGO_EMAIL_HOST` set, contact messages are
written to the container log. Messages go to the site's `CONTACT_EMAIL`
address, with the visitor's address in `Reply-To`.

Existing deployments can keep using `DJANGO_EMAIL_HOST`,
`DJANGO_EMAIL_PORT`, `DJANGO_EMAIL_HOST_USER`, `DJANGO_EMAIL_HOST_PASSWORD`,
`DJANGO_DEFAULT_FROM_EMAIL`, and either `DJANGO_EMAIL_USE_TLS=1` for STARTTLS
or `DJANGO_EMAIL_USE_SSL=1` for implicit TLS. `SMTP_HOST` takes precedence
when both configurations are present.

### Move an existing SQLite installation

Take a consistent SQLite backup and copy the existing media tree while the old
site is stopped or quiesced. Prepare a host directory containing the backup as
`db.sqlite3` and the photos under `media/`, preserving the relative media
paths. Give UID and GID 10001 write access to the directory, database, and
media tree so the app can write SQLite journals and create renditions.

Add a deployment-specific Compose override that bind-mounts this directory at
`/data` for **both** `migrate` and `web`. Use that override on every Compose
invocation. Run `docker compose up --wait --no-build` with the override,
verify `/healthz`, the archive, and a photo detail page, then switch the
reverse proxy.

## Releases

A successful `master` CI run publishes the image that passed both database
smoke tests as `ghcr.io/nijel/photoblog:sha-<full-commit-sha>`. Set up the
`ghcr-publish` GitHub environment for the default branch and grant this
repository access to publish the GHCR package.

The **Release** workflow runs Sundays at 10:00 UTC and can also be started
manually on `master`. It promotes the tested image to `YYYY.M.N` and
`latest` and creates a GitHub release for `vYYYY.M.N`. If CI has yet to
publish the commit's SHA image, wait for that run and retry. Rerun a failed
release attempt from its original workflow run to reuse the saved digest and
version.

For a deployment or upgrade, back up the database and media and set
`PHOTOBLOG_IMAGE` to the digest-qualified reference in the GitHub release:

```sh
docker compose pull
docker compose up --wait --no-build
```

Include the same Compose overrides used by the deployment. Check `/healthz`
and a published photo after the upgrade. For a rollback, set
`PHOTOBLOG_IMAGE` to the previous release digest and repeat the commands.
If the previous code cannot use the migrated schema, stop the deployment
and restore its matching database and media backup first.
