#!/usr/bin/env sh
set -eu

python -m alembic upgrade head
# Trust X-Forwarded-For from any address: the container is reachable only from
# Caddy, which sets that header to the real client IP. Rate limits per IP need it.
python -m uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" \
  --proxy-headers --forwarded-allow-ips "*"
