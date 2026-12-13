import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.api import rate_limit
from app.api.deps import get_current_user
from app.api.rate_limit import SlidingWindowLimiter
from app.api.v1 import qa
from app.core.exceptions import CredentialsException
from app.db.session import get_db
from app.main import create_app
from app.schemas.qa import AskQuestionResponse
from app.services import auth_service


def limiter(limit: int, window: int = 60) -> SlidingWindowLimiter:
    return SlidingWindowLimiter("test", window, lambda: limit)


def test_hits_up_to_the_limit_pass_and_the_next_waits_for_the_oldest_to_expire() -> None:
    lim = limiter(3, window=60)

    assert [lim.retry_after("a", now=t) for t in (0, 10, 20)] == [None, None, None]
    # The hit at t=0 leaves the window at t=60, 35 s after t=25.
    assert lim.retry_after("a", now=25) == 36
    # Other keys have their own count.
    assert lim.retry_after("b", now=25) is None


def test_a_refused_hit_does_not_push_the_wait_out() -> None:
    lim = limiter(1, window=60)
    lim.retry_after("a", now=0)

    for t in (1, 2, 3):
        lim.retry_after("a", now=t)

    assert lim.retry_after("a", now=61) is None


def test_a_limit_of_zero_turns_the_limiter_off() -> None:
    lim = limiter(0)

    assert all(lim.retry_after("a", now=t) is None for t in range(100))


def test_expired_keys_are_swept_once_many_are_tracked(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rate_limit, "SWEEP_ABOVE_KEYS", 5)
    lim = limiter(1, window=60)
    for n in range(10):
        lim.retry_after(f"made-up-{n}@example.com", now=0)

    lim.retry_after("fresh", now=100)

    assert list(lim._hits) == ["fresh"]


# ── Through the app ────────────────────────────────────────────────────────────


@pytest.fixture
def app():
    app = create_app()

    async def no_db():
        yield None

    app.dependency_overrides[get_db] = no_db
    return app


def test_a_sign_in_flood_from_one_ip_is_refused(app, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rate_limit.settings, "LOGIN_ATTEMPTS_PER_IP_15_MIN", 3)

    async def wrong_password(self, email, password, request):
        raise CredentialsException("Invalid email or password")

    monkeypatch.setattr(auth_service.AuthService, "login", wrong_password)
    client = TestClient(app)

    codes = [
        client.post(
            "/api/v1/auth/login", json={"email": f"user{n}@example.com", "password": "guess12345"}
        ).status_code
        for n in range(5)
    ]

    assert codes == [401, 401, 401, 429, 429]
    refused = client.post(
        "/api/v1/auth/login", json={"email": "user9@example.com", "password": "guess12345"}
    )
    assert refused.json()["detail"].startswith("Too many sign-in attempts. Try again in")
    assert 0 < int(refused.headers["Retry-After"]) <= 15 * 60


def test_sign_in_attempts_on_one_email_are_limited_whatever_the_ip(
    app, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(rate_limit.settings, "LOGIN_ATTEMPTS_PER_IP_15_MIN", 100)
    monkeypatch.setattr(rate_limit.settings, "LOGIN_ATTEMPTS_PER_EMAIL_15_MIN", 2)

    async def wrong_password(self, email, password, request):
        raise CredentialsException("Invalid email or password")

    monkeypatch.setattr(auth_service.AuthService, "login", wrong_password)
    client = TestClient(app)

    def attempt(email: str) -> int:
        return client.post(
            "/api/v1/auth/login", json={"email": email, "password": "guess12345"}
        ).status_code

    assert [attempt("victim@example.com") for _ in range(3)] == [401, 401, 429]
    # Matched case-insensitively, and other accounts are unaffected.
    assert attempt("VICTIM@example.com") == 429
    assert attempt("someone-else@example.com") == 401


def test_asks_are_limited_per_user(app, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rate_limit.settings, "ASKS_PER_USER_PER_HOUR", 2)

    class Answers:
        def __init__(self, user_id):
            pass

        async def answer(self, **kwargs):
            return AskQuestionResponse(answer="Not found.", evidence=[], insufficient_evidence=True)

    monkeypatch.setattr(qa, "GroundedAnswerService", Answers)
    users = {"current": SimpleNamespace(id=uuid.uuid4())}
    app.dependency_overrides[get_current_user] = lambda: users["current"]
    client = TestClient(app)

    def ask() -> int:
        return client.post("/api/v1/qa/ask", json={"question": "What is said?"}).status_code

    assert [ask() for _ in range(3)] == [200, 200, 429]
    # A chat question counts toward the same hourly limit.
    chat = client.post(
        f"/api/v1/chat/sessions/{uuid.uuid4()}/ask", json={"question": "And then?"}
    )
    assert chat.status_code == 429
    assert chat.json()["detail"].startswith("You have asked the most questions allowed in an hour.")
    # Another user has their own count.
    users["current"] = SimpleNamespace(id=uuid.uuid4())
    assert ask() == 200


@pytest.mark.parametrize(
    ("limiter_name", "path", "body"),
    [
        ("comparisons", "/api/v1/compare", {"topic": "x", "source_ids": [str(uuid.uuid4())] * 2}),
        ("briefs", "/api/v1/briefs", {"space_id": str(uuid.uuid4()), "title": "x"}),
    ],
)
def test_comparisons_and_briefs_are_limited_per_user(
    app, monkeypatch: pytest.MonkeyPatch, limiter_name: str, path: str, body: dict
) -> None:
    user = SimpleNamespace(id=uuid.uuid4())
    app.dependency_overrides[get_current_user] = lambda: user
    lim = getattr(rate_limit, limiter_name)
    monkeypatch.setattr(lim, "_limit", lambda: 2)
    # Use up the hour; the limit is checked before the route does any work.
    for _ in range(2):
        assert lim.retry_after(str(user.id)) is None

    response = TestClient(app).post(path, json=body)

    assert response.status_code == 429
    assert "Try again in" in response.json()["detail"]
