"""HTTP client for the two Duolingo Chess endpoints the extension uses.

* ``GET /chess/1/{userId}/matches?matchesLimit=N``  -> match list
* ``GET /chess/1/{userId}/matches/{matchId}``       -> one match

Every request (including retries) goes through one rate limiter, so the
client never sends more than one request per ``min_interval`` seconds.
Authentication failures are raised immediately and never retried.
"""

from __future__ import annotations

import email.utils
import random
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable
from urllib.parse import quote

import requests

from . import __version__
from .settings import Credentials

BASE_URL = "https://www.duolingo.com"
USER_AGENT = f"duochess-export/{__version__} (personal match archive)"


class ApiError(Exception):
    """The API did not return usable data."""


class AuthError(ApiError):
    """The API rejected the credentials (or redirected to a login page)."""


class NotFoundError(ApiError):
    """HTTP 404 for a specific resource."""


class RateLimiter:
    """Ensures at least ``min_interval`` seconds between consecutive calls."""

    def __init__(
        self,
        min_interval: float,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.min_interval = min_interval
        self._clock = clock
        self._sleep = sleep
        self._last: float | None = None

    def wait(self) -> None:
        if self._last is not None:
            delay = self._last + self.min_interval - self._clock()
            if delay > 0:
                self._sleep(delay)
        self._last = self._clock()


@dataclass(frozen=True)
class RetryPolicy:
    max_attempts: int = 6
    base_delay: float = 2.0
    max_delay: float = 60.0
    max_retry_after: float = 300.0
    retry_statuses: frozenset[int] = frozenset({429, 500, 502, 503, 504})

    def backoff(self, attempt: int, rng: Callable[[], float]) -> float:
        """Exponential backoff for retry number *attempt* (1-based), 50-100% jitter."""
        delay = min(self.max_delay, self.base_delay * 2 ** (attempt - 1))
        return delay * (0.5 + 0.5 * rng())


def parse_retry_after(value: str | None, now: datetime | None = None) -> float | None:
    """Seconds to wait from a Retry-After header (delta-seconds or HTTP-date)."""
    if not value:
        return None
    value = value.strip()
    if value.isdigit():
        return float(value)
    try:
        when = email.utils.parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    now = now or datetime.now(timezone.utc)
    return max(0.0, (when - now).total_seconds())


class DuolingoClient:
    def __init__(
        self,
        credentials: Credentials,
        *,
        session: Any = None,
        rate_limiter: RateLimiter | None = None,
        retry: RetryPolicy | None = None,
        sleep: Callable[[float], None] = time.sleep,
        rng: Callable[[], float] = random.random,
        timeout: float = 30.0,
        base_url: str = BASE_URL,
        log: Callable[[str], None] = print,
    ) -> None:
        self.credentials = credentials
        self.session = session if session is not None else requests.Session()
        self.rate_limiter = rate_limiter or RateLimiter(1.0)
        self.retry = retry or RetryPolicy()
        self._sleep = sleep
        self._rng = rng
        self.timeout = timeout
        self.base_url = base_url.rstrip("/")
        self._log = log
        self.requests_sent = 0

    # -- endpoints --------------------------------------------------------

    def match_list(self, limit: int) -> Any:
        return self._get_json(
            f"/chess/1/{self.credentials.user_id}/matches",
            params={"matchesLimit": str(limit)},
        )

    def match_detail(self, match_id: str) -> Any:
        return self._get_json(
            f"/chess/1/{self.credentials.user_id}/matches/{quote(match_id, safe='')}"
        )

    # -- transport ----------------------------------------------------------

    def _get_json(self, path: str, params: dict[str, str] | None = None) -> Any:
        url = self.base_url + path
        headers = {
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
            **self.credentials.headers(),
        }
        policy = self.retry
        for attempt in range(1, policy.max_attempts + 1):
            last_attempt = attempt == policy.max_attempts
            self.rate_limiter.wait()
            self.requests_sent += 1
            try:
                resp = self.session.get(
                    url,
                    params=params,
                    headers=headers,
                    timeout=self.timeout,
                    allow_redirects=False,
                )
            except (requests.ConnectionError, requests.Timeout) as exc:
                if last_attempt:
                    raise ApiError(f"GET {path}: network error after {attempt} attempts: {exc}") from exc
                delay = policy.backoff(attempt, self._rng)
                self._log(f"  network error ({type(exc).__name__}); retry {attempt} in {delay:.1f}s")
                self._sleep(delay)
                continue

            status = resp.status_code
            if status in (401, 403):
                raise AuthError(
                    f"GET {path}: HTTP {status}: the API refused the request (credentials missing, "
                    "expired or rejected, or the request was blocked)."
                )
            if 300 <= status < 400:
                location = resp.headers.get("Location", "?")
                raise AuthError(
                    f"GET {path}: HTTP {status} redirect to {location!r}; this is usually the "
                    "login page, i.e. the credentials were not accepted."
                )
            if status == 404:
                raise NotFoundError(f"GET {path}: HTTP 404")
            if status in policy.retry_statuses:
                if last_attempt:
                    raise ApiError(f"GET {path}: HTTP {status} after {attempt} attempts")
                delay = parse_retry_after(resp.headers.get("Retry-After"))
                if delay is None:
                    delay = policy.backoff(attempt, self._rng)
                delay = min(delay, policy.max_retry_after)
                self._log(f"  HTTP {status}; retry {attempt} in {delay:.1f}s")
                self._sleep(delay)
                continue
            if status != 200:
                raise ApiError(f"GET {path}: unexpected HTTP {status}")

            try:
                return resp.json()
            except ValueError as exc:
                content_type = resp.headers.get("Content-Type", "")
                head = (resp.text or "")[:200].lstrip().lower()
                if "html" in content_type or head.startswith("<"):
                    raise AuthError(
                        f"GET {path}: got HTML instead of JSON, usually a login page; "
                        "the credentials were probably not accepted."
                    ) from exc
                raise ApiError(f"GET {path}: response is not JSON ({content_type or 'no content type'})") from exc
        raise AssertionError("unreachable")  # pragma: no cover
