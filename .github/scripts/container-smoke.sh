#!/usr/bin/env bash
set -euo pipefail

database=$1
compose_files=(-f compose.yml)
case "$database" in
    sqlite3) vendor=sqlite ;;
    postgresql)
        vendor=postgresql
        compose_files+=(-f compose.postgresql.yml)
        ;;
    *) exit 2 ;;
esac

export DJANGO_SECRET_KEY=photoblog-container-smoke-test
export PHOTOBLOG_DB_PASSWORD=photoblog-container-smoke-test
export PHOTOBLOG_HTTPS=0
export PHOTOBLOG_IMAGE=${PHOTOBLOG_IMAGE:-photoblog:local}
export PHOTOBLOG_PORT=0

compose() {
    docker compose --project-name "photoblog-smoke-$database-$$" "${compose_files[@]}" "$@"
}

cleanup() {
    local status=$?
    if [ "$status" -ne 0 ]; then
        compose logs || true
    fi
    compose down --volumes
    return "$status"
}
trap cleanup EXIT

get() {
    local path=$1
    shift
    curl --silent --show-error --fail --noproxy '*' --max-time 10 "$@" "$base_url$path"
}

compose up --wait --wait-timeout 90 --no-build
base_url="http://$(compose port web 8000)"
get /healthz | cmp - <(printf 'ok\n')
favicon_redirect=$(get /favicon.ico --output /dev/null --write-out '%{http_code} %{redirect_url}')
test "$favicon_redirect" = "301 $base_url/static/favicon.ico"
favicon_cache=$(get /static/favicon.ico --output /dev/null --write-out '%header{cache-control}')
test "$favicon_cache" = "max-age=86400"
get /static/favicon.ico | cmp - posts/static/favicon.ico
home=$(get /)
stylesheet=$(sed -nE 's@.*href="(/static/style\.[0-9a-f]{12}\.css)".*@\1@p' <<< "$home")
test -n "$stylesheet"
css=$(get "$stylesheet")
font=$(sed -nE 's@.*url\("(ConthraxSb-Regular\.[0-9a-f]{12}\.woff2)"\).*@\1@p' <<< "$css")
test -n "$font"
get "/static/$font" | cmp - posts/static/ConthraxSb-Regular.woff2
navigation_script=$(sed -nE 's@.*src="(/static/navigation\.[0-9a-f]{12}\.js)".*@\1@p' <<< "$home")
test -n "$navigation_script"
get "$navigation_script" | cmp - posts/static/navigation.js
contact=$(get /kontakt/)
grep -Fq 'name="subject"' <<< "$contact"
grep -Fq 'name="challenge"' <<< "$contact"
contact_script=$(sed -nE 's@.*src="(/static/contact\.[0-9a-f]{12}\.js)".*@\1@p' <<< "$contact")
test -n "$contact_script"
get "$contact_script" > /dev/null

detail=$(compose exec -T -e EXPECTED_VENDOR="$vendor" web python - <<'PY'
import os
from io import BytesIO

import django

django.setup()

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from PIL import Image

from posts.models import Category, Entry

assert connection.vendor == os.environ["EXPECTED_VENDOR"]
with BytesIO() as data:
    Image.new("RGB", (640, 480), "navy").save(data, format="JPEG")
    image = SimpleUploadedFile("smoke.jpg", data.getvalue(), "image/jpeg")
category = Category.objects.create(name="Smoke test", slug="smoke-test")
entry = Entry.objects.create(
    title="Container smoke test",
    slug="container-smoke-test",
    category=category,
    summary="Smoke test summary",
    body="Smoke test body",
    image=image,
)
print(entry.get_absolute_url())
PY
)

page=$(get "$detail")
grep -Fq 'Container smoke test' <<< "$page"
share_script=$(sed -nE 's@.*src="(/static/share\.[0-9a-f]{12}\.js)".*@\1@p' <<< "$page")
test -n "$share_script"
get "$share_script" | cmp - posts/static/share.js
rendition=$(sed -nE 's@.*<img src="(/media/[^"]+)" alt="Container smoke test".*@\1@p' <<< "$page")
test -n "$rendition"
original=$(compose exec -T web python manage.py shell --verbosity 0 -c \
    'from posts.models import Entry; print(Entry.objects.get(slug="container-smoke-test").image.url)')
original_checksum=$(get "$original" | sha256sum)
rendition_checksum=$(get "$rendition" | sha256sum)

compose up --wait --wait-timeout 90 --no-build --force-recreate --no-deps web
base_url="http://$(compose port web 8000)"
page=$(get "$detail")
grep -Fq 'Container smoke test' <<< "$page"
test "$(get "$original" | sha256sum)" = "$original_checksum"
test "$(get "$rendition" | sha256sum)" = "$rendition_checksum"
