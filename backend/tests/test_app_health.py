import asyncio

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.services import health_service


def test_health_endpoint_reports_ok() -> None:
    client = TestClient(create_app())

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": "0.1.0"}


def test_openapi_schema_exposes_health_route() -> None:
    client = TestClient(create_app())

    response = client.get("/api/openapi.json")

    assert response.status_code == 200
    assert "/health" in response.json()["paths"]


@pytest.fixture
def dependency_checks(monkeypatch):
    """Replace the real checks with ones that pass unless a test makes them fail."""
    calls = {"database": 0, "redis": 0, "qdrant": 0, "openrouter": 0}
    failing: set[str] = set()

    def make_check(name: str):
        async def check() -> None:
            calls[name] += 1
            if name in failing:
                raise ConnectionError(f"{name} is down: password=secret")

        return check

    monkeypatch.setattr(health_service, "CHECKS", {name: make_check(name) for name in calls})
    health_service.reset_cache()
    yield calls, failing
    health_service.reset_cache()


def test_readiness_reports_ok_when_every_dependency_answers(dependency_checks) -> None:
    client = TestClient(create_app())

    response = client.get("/health/ready")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "checks": {"database": "ok", "redis": "ok", "qdrant": "ok", "openrouter": "ok"},
    }


def test_readiness_returns_503_naming_the_failed_dependency_without_details(
    dependency_checks,
) -> None:
    _, failing = dependency_checks
    failing.add("qdrant")
    client = TestClient(create_app())

    response = client.get("/health/ready")

    assert response.status_code == 503
    assert response.json() == {
        "status": "unavailable",
        "checks": {
            "database": "ok",
            "redis": "ok",
            "qdrant": "unavailable",
            "openrouter": "ok",
        },
    }
    assert "secret" not in response.text


def test_readiness_reuses_a_recent_result(dependency_checks) -> None:
    calls, _ = dependency_checks
    client = TestClient(create_app())

    client.get("/health/ready")
    client.get("/health/ready")

    assert calls == {"database": 1, "redis": 1, "qdrant": 1, "openrouter": 1}


@pytest.mark.asyncio
async def test_readiness_check_times_out_a_hanging_dependency(monkeypatch) -> None:
    async def hang() -> None:
        await asyncio.sleep(60)

    monkeypatch.setattr(health_service, "CHECK_TIMEOUT_SECONDS", 0.01)
    monkeypatch.setattr(health_service, "CHECKS", {"qdrant": hang})
    health_service.reset_cache()

    assert await health_service.check_dependencies() == {"qdrant": "unavailable"}
    health_service.reset_cache()


def test_readiness_covers_every_service_the_app_needs() -> None:
    assert set(health_service.CHECKS) == {"database", "redis", "qdrant", "openrouter"}


@pytest.mark.asyncio
async def test_readiness_reports_a_missing_openrouter_key(monkeypatch) -> None:
    # conftest.py blanks the key.
    check = health_service.CHECKS["openrouter"]
    monkeypatch.setattr(health_service, "CHECKS", {"openrouter": check})
    health_service.reset_cache()

    assert await health_service.check_dependencies() == {"openrouter": "unavailable"}
    health_service.reset_cache()
