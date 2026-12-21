#!/bin/sh
# Render start command (render.yaml dockerCommand). Render passes a quoted "sh -c ..." command to the
# shell with its quotes intact, so the sequence lives here. Free plan: no pre-deploy step, so
# migrations run at start (single instance only).
set -e
# Fail with a precise message before alembic imports the settings. The value is never printed (it holds a password).
if [ -z "${ASAA_AP_DATABASE_URL:-}" ]; then
  echo "render-start: ASAA_AP_DATABASE_URL is not set on this Render service. Set it (Environment tab or an env group) to" >&2
  echo "render-start: postgresql+psycopg://USER:PASSWORD@HOST/DB?sslmode=require. Production refuses to start without PostgreSQL." >&2
  exit 1
fi
alembic upgrade head
exec uvicorn asaa_ap.main:app --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers
