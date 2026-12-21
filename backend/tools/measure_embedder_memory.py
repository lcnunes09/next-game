#!/usr/bin/env python3
"""Show how much memory the embedding model costs with and without the embedder service.

Run it where the model files exist (the backend container):

    docker compose exec backend python tools/measure_embedder_memory.py

or, from a checkout with the model cached locally:

    cd backend && python tools/measure_embedder_memory.py

It starts three things and reads their memory from /proc (Linux only; the
"proportional" figure divides shared library pages between the processes that
share them, so adding processes up gives the real total):

  1. A process that embeds one text in-process (what each API or Celery
     process did before the service).
  2. The embedder service, with a short idle timeout, measured idle, while the
     model is loaded, and again after the idle timeout has released it.
  3. A process that embeds one text through the service (what an API or Celery
     process does now).

Then it prints the estimated total for this stack (4 API workers + 3 Celery
processes) both ways. Exits non-zero if the service does not save memory.
"""
import argparse
import os
import subprocess
import sys
import tempfile
import time
import urllib.request

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KEY = "measure-embedder-memory-key-0123456789abcdef"
PORT = 8199

EMBED_ONE = (
    "import sys; from services.embeddings import embed_text; embed_text('action rpg with dark fantasy'); "
    "print('READY', flush=True); sys.stdin.readline()"
)


def proportional_mb(pid: int) -> float:
    """Proportional set size of one process, in MB."""
    with open(f"/proc/{pid}/smaps_rollup") as fh:
        for line in fh:
            if line.startswith("Pss:"):
                return int(line.split()[1]) / 1024
    return 0.0


def children_of(pid: int) -> list[int]:
    """Direct child process ids, read from /proc."""
    kids = []
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        try:
            with open(f"/proc/{entry}/stat") as fh:
                parent = int(fh.read().rsplit(") ", 1)[1].split()[1])
        except (FileNotFoundError, ProcessLookupError, IndexError):
            continue
        if parent == pid:
            kids.append(int(entry))
    return kids


def tree_mb(pid: int) -> float:
    """Proportional memory of a process plus all of its descendants."""
    total = proportional_mb(pid)
    for child in children_of(pid):
        try:
            total += tree_mb(child)
        except FileNotFoundError:
            pass
    return total


def spawn_embedding_process(env_extra: dict) -> subprocess.Popen:
    env = {**os.environ, "API_SECRET_KEY": KEY, **env_extra}
    proc = subprocess.Popen(
        [sys.executable, "-c", EMBED_ONE], cwd=BACKEND, env=env,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
    )
    line = proc.stdout.readline()
    if line.strip() != "READY":
        raise SystemExit("The embedding process failed to start; see its error above.")
    return proc


def wait_for_health(timeout: float = 60.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{PORT}/health", timeout=2).read()
            return
        except OSError:
            time.sleep(0.3)
    raise SystemExit("The embedder service did not start in time.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--idle-seconds", type=int, default=4, help="idle timeout given to the service (default 4)")
    parser.add_argument("--api-workers", type=int, default=4)
    parser.add_argument("--celery-processes", type=int, default=3)
    args = parser.parse_args()

    consumers = args.api_workers + args.celery_processes
    local_env = {k: v for k, v in os.environ.items() if k != "EMBEDDER_URL"}

    local = spawn_embedding_process({})
    in_process_mb = tree_mb(local.pid)
    local.stdin.close()
    local.wait()

    service_env = {
        **local_env, "API_SECRET_KEY": KEY,
        "EMBEDDER_IDLE_SECONDS": str(args.idle_seconds), "PYTHONPATH": BACKEND,
    }
    service = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "services.embedder_service:app", "--port", str(PORT), "--log-level", "warning"],
        cwd=BACKEND, env=service_env,
    )
    try:
        wait_for_health()
        service_idle_mb = tree_mb(service.pid)
        client = spawn_embedding_process({"EMBEDDER_URL": f"http://127.0.0.1:{PORT}"})
        client_mb = tree_mb(client.pid)
        service_loaded_mb = tree_mb(service.pid)
        client.stdin.close()
        client.wait()
        time.sleep(args.idle_seconds + 35)  # the idle check runs at most every 30 s
        service_after_mb = tree_mb(service.pid)
    finally:
        service.terminate()
        service.wait()

    before = consumers * in_process_mb
    while_used = consumers * client_mb + service_loaded_mb
    when_idle = consumers * client_mb + service_after_mb
    rows = [
        ("One process embedding in-process", in_process_mb),
        ("One process embedding through the service", client_mb),
        ("Service, never used", service_idle_mb),
        ("Service, model loaded", service_loaded_mb),
        ("Service, after the idle timeout", service_after_mb),
        (f"Whole stack, in-process ({consumers} processes)", before),
        (f"Whole stack, service, while in use", while_used),
        (f"Whole stack, service, when idle", when_idle),
    ]
    for label, mb in rows:
        print(f"{label:<52}{mb:>9.0f} MB")
    print(f"\nSaved while in use: {before - while_used:.0f} MB. Saved when idle: {before - when_idle:.0f} MB.")
    return 0 if while_used < before and when_idle < while_used else 1


if __name__ == "__main__":
    sys.exit(main())
