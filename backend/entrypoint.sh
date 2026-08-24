#!/bin/sh
set -e

# Schema is owned by Alembic only — do not use Base.metadata.create_all() in main.py.
# Report where the database stands before migrating, so a surprising jump is
# visible in the logs rather than silent.
python - <<'EOF'
import os
from sqlalchemy import create_engine, text

db_url = os.environ.get("DATABASE_URL", "")
if not db_url:
    raise SystemExit("DATABASE_URL is not set")

engine = create_engine(db_url)
with engine.connect() as conn:
    if conn.execute(text("SELECT to_regclass('alembic_version')")).scalar() is None:
        print("Empty database — running all migrations from base")
    else:
        row = conn.execute(text("SELECT version_num FROM alembic_version")).fetchone()
        print(f"Current Alembic revision: {row[0] if row else None}")
EOF

# Run all pending migrations (idempotent — skips already-applied ones)
alembic upgrade head

# Use --reload only in development (when ENVIRONMENT=development)
# For Docker, reload is unnecessary since code changes require container rebuild
# Use multiple workers to prevent one blocking request from freezing the entire backend
if [ "$ENVIRONMENT" = "development" ]; then
  exec uvicorn main:app --host 0.0.0.0 --port 8000 --reload
else
  exec uvicorn main:app --host 0.0.0.0 --port 8000 --workers 4
fi
