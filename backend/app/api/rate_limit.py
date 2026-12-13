"""In-memory sliding-window rate limits.

The API runs as one uvicorn process, so counting in memory is exact and costs
nothing; a Redis counter would spend a request-metered Upstash call on every hit,
including every request of a flood. Counts reset when the API restarts. If the
API ever runs as several processes, move these counts to Redis.

Client IPs come from X-Forwarded-For, which uvicorn trusts only because the
backend container is reachable from Caddy alone (start-web.sh).
"""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable

from fastapi import Depends, Request

from app.api.deps import CurrentUser
from app.core.config import settings
from app.core.exceptions import TooManyRequestsException
from app.services.source_limits import format_length

# Above this many tracked keys, expired ones are swept, so a flood of distinct
# keys (such as made-up emails) cannot grow memory without bound.
SWEEP_ABOVE_KEYS = 10_000


class SlidingWindowLimiter:
    def __init__(self, name: str, window_seconds: int, limit: Callable[[], int]):
        self.name = name
        self.window_seconds = window_seconds
        # Read on every hit, so a settings change (or a test) applies at once.
        self._limit = limit
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def retry_after(self, key: str, now: float | None = None) -> int | None:
        """Record a hit for `key`; return seconds to wait if it is over the limit.

        A refused hit is not recorded, so retrying early does not push the wait out.
        """
        limit = self._limit()
        if limit <= 0:
            return None
        now = time.monotonic() if now is None else now
        cutoff = now - self.window_seconds
        with self._lock:
            if len(self._hits) > SWEEP_ABOVE_KEYS:
                self._sweep(cutoff)
            hits = self._hits.setdefault(key, deque())
            while hits and hits[0] <= cutoff:
                hits.popleft()
            if len(hits) >= limit:
                return max(1, int(hits[len(hits) - limit] - cutoff) + 1)
            hits.append(now)
            return None

    def check(self, key: str, message: str) -> None:
        wait = self.retry_after(key)
        if wait is not None:
            raise TooManyRequestsException(
                f"{message} Try again in {format_length(wait)}.", retry_after_seconds=wait
            )

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()

    def _sweep(self, cutoff: float) -> None:
        for key in [key for key, hits in self._hits.items() if not hits or hits[-1] <= cutoff]:
            del self._hits[key]


FIFTEEN_MINUTES = 15 * 60
HOUR = 60 * 60

login_per_ip = SlidingWindowLimiter(
    "login_per_ip", FIFTEEN_MINUTES, lambda: settings.LOGIN_ATTEMPTS_PER_IP_15_MIN
)
login_per_email = SlidingWindowLimiter(
    "login_per_email", FIFTEEN_MINUTES, lambda: settings.LOGIN_ATTEMPTS_PER_EMAIL_15_MIN
)
asks = SlidingWindowLimiter("asks", HOUR, lambda: settings.ASKS_PER_USER_PER_HOUR)
comparisons = SlidingWindowLimiter(
    "comparisons", HOUR, lambda: settings.COMPARISONS_PER_USER_PER_HOUR
)
briefs = SlidingWindowLimiter("briefs", HOUR, lambda: settings.BRIEFS_PER_USER_PER_HOUR)

ALL_LIMITERS = (login_per_ip, login_per_email, asks, comparisons, briefs)


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def check_auth_attempt(request: Request, email: str | None = None) -> None:
    """Sign-in and sign-up attempts, per client IP and (for sign-in) per email."""
    message = "Too many sign-in attempts."
    login_per_ip.check(client_ip(request), message)
    if email:
        login_per_email.check(email.strip().lower(), message)


def per_user(limiter: SlidingWindowLimiter, message: str):
    """A route dependency that counts one hit for the signed-in user."""

    async def dependency(current_user: CurrentUser) -> None:
        limiter.check(str(current_user.id), message)

    return Depends(dependency)


AskLimit = per_user(asks, "You have asked the most questions allowed in an hour.")
CompareLimit = per_user(comparisons, "You have run the most comparisons allowed in an hour.")
BriefLimit = per_user(briefs, "You have created the most briefs allowed in an hour.")
