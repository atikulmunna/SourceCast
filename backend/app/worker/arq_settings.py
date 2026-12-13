"""
Arq worker configuration.

Run the worker with:
    python worker.py

Or directly:
    .venv/Scripts/python.exe worker.py
"""

from arq import cron
from arq.connections import RedisSettings

from app.core.config import settings
from app.services.openrouter_client import close_openrouter_client
from app.worker.ingestion_tasks import ingest_source
from app.worker.maintenance_tasks import sweep_stale_jobs_task


async def _shutdown(ctx: dict) -> None:
    await close_openrouter_client()


class WorkerSettings:
    """Arq WorkerSettings class; arq discovers this automatically."""

    functions = [ingest_source]

    # Every 10 minutes, and once at startup (when the worker may have died mid-job),
    # mark jobs whose heartbeat expired STALE. Each run costs a few Redis commands,
    # so it stays infrequent on request-metered Redis.
    cron_jobs = [
        cron(
            sweep_stale_jobs_task,
            minute=set(range(0, 60, 10)),
            run_at_startup=True,
            timeout=60,
        )
    ]

    redis_settings = RedisSettings.from_dsn(settings.REDIS_URL)

    # Maximum number of concurrent jobs
    max_jobs = settings.WORKER_MAX_JOBS

    # Slow idle polling keeps managed Redis free-tier request usage under control.
    poll_delay = settings.WORKER_POLL_DELAY_SECONDS

    # Timeout per job in seconds: 2 hours for long-form content
    job_timeout = 7200

    # How long to keep job results in Redis
    keep_result = 3600  # 1 hour

    # Retry failed jobs up to this many times
    max_tries = 1  # IngestionJob.max_retries handles retry logic in DB

    on_startup = None
    on_shutdown = _shutdown
