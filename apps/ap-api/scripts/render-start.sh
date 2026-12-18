#!/bin/sh
# Render start command (render.yaml dockerCommand). Render passes a quoted "sh -c ..." command to the
# shell with its quotes intact, so the sequence lives here. Free plan: no pre-deploy step, so
# migrations run at start (single instance only).
set -e
alembic upgrade head
exec uvicorn asaa_ap.main:app --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers
