#!/bin/bash
# PM2-invoked launcher for kw-api. Sources .env then execs uvicorn.
set -a
source "$(dirname "$0")/.env"
set +a
exec "$(dirname "$0")/venv/bin/uvicorn" app:app --host 127.0.0.1 --port 4010
