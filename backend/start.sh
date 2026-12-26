#!/bin/sh
# How the container starts: bring the tables up to date, fill them if they are empty, then serve.
set -e

alembic upgrade head
python -m app.seed --if-empty

# exec, so that uvicorn itself receives the signal to stop.
# One worker, because an order wakes the simulator only inside its own process.
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --workers 1 \
  --timeout-graceful-shutdown 10
