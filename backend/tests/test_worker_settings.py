from app.worker.arq_settings import WorkerSettings
from app.worker.maintenance_tasks import sweep_stale_jobs_task


def test_worker_settings_use_request_conscious_defaults() -> None:
    assert WorkerSettings.max_jobs == 1
    assert WorkerSettings.poll_delay >= 10


def test_worker_sweeps_stale_jobs_at_startup_and_every_ten_minutes() -> None:
    [sweep] = WorkerSettings.cron_jobs

    assert sweep.coroutine is sweep_stale_jobs_task
    assert sweep.run_at_startup is True
    assert sweep.minute == {0, 10, 20, 30, 40, 50}
