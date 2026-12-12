#!/usr/bin/env bash
set -euo pipefail

# Run database migrations automatically when starting the Gunicorn server.
if [ "${1:-}" = "gunicorn" ]; then
    python manage.py migrate --noinput
fi

exec "$@"
