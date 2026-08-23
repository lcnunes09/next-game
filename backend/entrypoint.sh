#!/bin/sh
set -e

# Align Alembic when the DB predates migrations, then apply pending revisions.
# Schema is owned by Alembic only — do not use Base.metadata.create_all() in main.py.
python - <<'EOF'
import os, subprocess
from sqlalchemy import create_engine, text

db_url = os.environ.get("DATABASE_URL", "")
if not db_url:
    raise SystemExit("DATABASE_URL is not set")

engine = create_engine(db_url)
with engine.connect() as conn:
    # Check if alembic_version table exists
    av_exists = conn.execute(text("SELECT to_regclass('alembic_version')")).scalar()

    if av_exists is None:
        # Only a legacy DB (tables created by SQLAlchemy before Alembic existed)
        # should be stamped. A fresh, empty DB must run 0001 to create the tables.
        legacy = conn.execute(text("SELECT to_regclass('user_games')")).scalar()
        if legacy is None:
            print("Empty database — running all migrations from base")
        else:
            print("No alembic_version table — stamping at 0001 (legacy DB bootstrap)")
            subprocess.run(["alembic", "stamp", "0001"], check=True)
    else:
        # Read current revision
        row = conn.execute(text("SELECT version_num FROM alembic_version")).fetchone()
        current = row[0] if row else None
        print(f"Current Alembic revision: {current}")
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
