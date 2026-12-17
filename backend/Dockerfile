FROM python:3.12-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libpq-dev \
    cmake \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
# Install CPU-only PyTorch first so sentence-transformers doesn't pull GPU (~2 GB) wheel
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu
RUN pip install --no-cache-dir -r requirements.txt

# Bake the embedding model into the image (specs/model-lifecycle.md, Phase 1).
# /opt/hf-cache sits outside /app on purpose: compose bind-mounts ./backend
# over /app, which would hide anything stored there. Only embeddings.py is
# copied for this step, so the model name has one source of truth and this
# ~90 MB layer is rebuilt only when that file (or the deps above) change.
ENV HF_HOME=/opt/hf-cache
COPY services/embeddings.py /tmp/embeddings.py
RUN python /tmp/embeddings.py --download && rm /tmp/embeddings.py

# From here on, nothing in the image may reach the Hugging Face Hub. The code
# also loads with local_files_only=True; these cover transformers internals.
ENV HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1

COPY . .

EXPOSE 8000

COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

# Detect whether the DB was bootstrapped via SQLAlchemy (stamp 0001 if needed),
# then run any pending Alembic migrations, then start the server.
CMD ["/entrypoint.sh"]
