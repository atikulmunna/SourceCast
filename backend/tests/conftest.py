import pytest

from app.api import rate_limit
from app.core.config import settings
from app.services import openrouter_client, url_guard


@pytest.fixture(autouse=True)
def _no_real_openrouter_calls(monkeypatch: pytest.MonkeyPatch):
    """Tests never spend OpenRouter credits.

    `backend/.env` may hold a real key on a developer machine. Blank it so any
    code path that reaches the shared client fails fast instead of calling out;
    tests that need the client inject a fake transport.
    """
    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "")
    monkeypatch.setattr(openrouter_client, "_client", None)
    yield


@pytest.fixture(autouse=True)
def _fresh_rate_limits():
    """Rate limit counts live in memory for the process; start each test at zero."""
    for limiter in rate_limit.ALL_LIMITERS:
        limiter.reset()
    yield


@pytest.fixture(autouse=True)
def _public_dns(monkeypatch: pytest.MonkeyPatch):
    """Resolve every host to a public address, so tests never wait on real DNS.

    tests/test_url_guard.py swaps in its own answers or the real resolver.
    """

    async def resolve(host: str, port: int) -> list[str]:
        return ["93.184.215.14"]

    monkeypatch.setattr(url_guard, "resolve", resolve)
    yield
