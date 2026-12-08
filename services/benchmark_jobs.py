"""Run slow benchmark lookups in the background so no HTTP request stays open
long enough for a proxy (Cloudflare ~100s) to time out. The client starts a
job, then polls its status.

State is in-process memory: fine for a single worker; with several workers the
status request must reach the worker that started the job.
"""
import asyncio
import logging

from app.db.db import SessionLocal
from app.services.benchmark_search_service import search_and_save_benchmarks
from app.services.benchmark_service import refresh_amfi_benchmarks, refresh_nav_data

log = logging.getLogger(__name__)

KINDS = ("ai", "amfi", "nav")

# (user_id, kind) -> {"status": "running"|"done"|"error", "result", "error"}
_JOBS: dict[tuple[str, str], dict] = {}
_TASKS: set[asyncio.Task] = set()


def get_job(user_id: str, kind: str) -> dict:
    return _JOBS.get((user_id, kind)) or {"status": "idle", "result": None, "error": None}


async def _run(user_id: str, kind: str, nav_date) -> None:
    key = (user_id, kind)
    try:
        async with SessionLocal() as db:
            if kind == "ai":
                result = await search_and_save_benchmarks(db, user_id, nav_date)
            elif kind == "nav":
                result = await refresh_nav_data(db, user_id)
            else:
                result = await refresh_amfi_benchmarks(db, user_id)
        _JOBS[key] = {"status": "done", "result": result, "error": None}
    except Exception as exc:  # incl. "no prompt saved"
        log.exception("benchmark job %s failed", key)
        _JOBS[key] = {"status": "error", "result": None, "error": str(exc)[:500]}


def start_job(user_id: str, kind: str, nav_date=None) -> dict:
    """Start a job unless one is already running for this investor + kind."""
    key = (user_id, kind)
    if _JOBS.get(key, {}).get("status") == "running":
        return _JOBS[key]
    _JOBS[key] = {"status": "running", "result": None, "error": None}
    task = asyncio.create_task(_run(user_id, kind, nav_date))
    _TASKS.add(task)
    task.add_done_callback(_TASKS.discard)
    return _JOBS[key]
