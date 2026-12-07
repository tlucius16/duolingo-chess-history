"""HTTP client: rate limiting, retries with backoff, auth detection (no network)."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
import requests

from duochess.client import (
    ApiError,
    AuthError,
    DuolingoClient,
    NotFoundError,
    RateLimiter,
    RetryPolicy,
    parse_retry_after,
)
from duochess.settings import Credentials
from fakes import FakeClock, FakeResponse, FakeSession

CREDS = Credentials(user_id="123", user_id_source="test", jwt="aaa.bbb.ccc")


def make_client(responses, clock=None):
    clock = clock or FakeClock()
    session = FakeSession(responses)
    client = DuolingoClient(
        CREDS,
        session=session,
        rate_limiter=RateLimiter(1.0, clock=clock, sleep=clock.sleep),
        retry=RetryPolicy(max_attempts=4, base_delay=2.0, max_delay=60.0),
        sleep=clock.sleep,
        rng=lambda: 1.0,  # no jitter: backoff = full delay
        log=lambda msg: None,
    )
    return client, session, clock


# -- rate limiter -----------------------------------------------------------


def test_rate_limiter_spaces_calls():
    clock = FakeClock()
    limiter = RateLimiter(1.0, clock=clock, sleep=clock.sleep)
    limiter.wait()                 # first call: no wait
    limiter.wait()                 # immediately after: waits 1s
    clock.advance(0.4)
    limiter.wait()                 # 0.4s later: waits 0.6s
    clock.advance(5)
    limiter.wait()                 # long after: no wait
    assert clock.sleeps == pytest.approx([1.0, 0.6])


def test_requests_are_at_least_one_second_apart():
    ok = FakeResponse(200, {"match": {}})
    client, session, clock = make_client([ok, ok, ok])
    times = []
    for _ in range(3):
        client.match_detail("m")
        times.append(clock.now)
    assert all(b - a >= 1.0 for a, b in zip(times, times[1:]))


# -- endpoints and headers ----------------------------------------------------


def test_urls_params_and_headers():
    client, session, _ = make_client([FakeResponse(200, {"matchHistory": []}), FakeResponse(200, {"match": {}})])
    client.match_list(10000)
    client.match_detail("a/b c")
    (url1, kw1), (url2, _) = session.calls
    assert url1 == "https://www.duolingo.com/chess/1/123/matches"
    assert kw1["params"] == {"matchesLimit": "10000"}
    assert kw1["allow_redirects"] is False
    assert url2 == "https://www.duolingo.com/chess/1/123/matches/a%2Fb%20c"
    headers = kw1["headers"]
    assert headers["Authorization"] == "Bearer aaa.bbb.ccc"
    assert headers["Cookie"] == "jwt_token=aaa.bbb.ccc"
    assert "@" not in headers["User-Agent"]


# -- retries --------------------------------------------------------------------


@pytest.mark.parametrize("status", [429, 500, 502, 503, 504])
def test_retries_transient_statuses_with_exponential_backoff(status):
    client, session, clock = make_client([FakeResponse(status), FakeResponse(status), FakeResponse(200, {"ok": 1})])
    assert client.match_detail("m") == {"ok": 1}
    assert len(session.calls) == 3
    backoffs = [s for s in clock.sleeps if s >= 2.0]
    assert backoffs == pytest.approx([2.0, 4.0])


def test_retry_after_header_is_honoured():
    client, _, clock = make_client([FakeResponse(429, headers={"Retry-After": "7"}), FakeResponse(200, {"ok": 1})])
    client.match_detail("m")
    assert 7.0 in clock.sleeps


def test_gives_up_after_max_attempts():
    client, session, _ = make_client([FakeResponse(503)] * 4)
    with pytest.raises(ApiError, match="503 after 4 attempts"):
        client.match_detail("m")
    assert len(session.calls) == 4


def test_network_errors_are_retried():
    client, session, _ = make_client([requests.ConnectionError("boom"), requests.Timeout("slow"), FakeResponse(200, {"ok": 1})])
    assert client.match_detail("m") == {"ok": 1}
    assert len(session.calls) == 3


def test_network_errors_give_up_eventually():
    client, _, _ = make_client([requests.ConnectionError("boom")] * 4)
    with pytest.raises(ApiError, match="network error after 4 attempts"):
        client.match_detail("m")


def test_parse_retry_after():
    now = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
    assert parse_retry_after("120") == 120.0
    assert parse_retry_after("Thu, 01 Jan 2026 12:00:30 GMT", now=now) == 30.0
    assert parse_retry_after("Thu, 01 Jan 2026 11:00:00 GMT", now=now) == 0.0
    assert parse_retry_after("soon") is None
    assert parse_retry_after(None) is None


# -- auth and schema-level failures (never retried) ---------------------------------


@pytest.mark.parametrize("status", [401, 403])
def test_auth_rejection_stops_immediately(status):
    client, session, _ = make_client([FakeResponse(status, {"error": "nope"})])
    with pytest.raises(AuthError, match=f"HTTP {status}"):
        client.match_list(10)
    assert len(session.calls) == 1


def test_redirect_to_login_is_an_auth_error():
    client, _, _ = make_client([FakeResponse(302, headers={"Location": "https://www.duolingo.com/log-in"})])
    with pytest.raises(AuthError, match="log-in"):
        client.match_list(10)


def test_html_instead_of_json_is_an_auth_error():
    client, _, _ = make_client([FakeResponse(200, headers={"Content-Type": "text/html"}, text="<!DOCTYPE html><html>")])
    with pytest.raises(AuthError, match="HTML"):
        client.match_list(10)


def test_other_non_json_is_an_api_error():
    client, _, _ = make_client([FakeResponse(200, headers={"Content-Type": "text/plain"}, text="hello")])
    with pytest.raises(ApiError, match="not JSON") as info:
        client.match_list(10)
    assert not isinstance(info.value, AuthError)


def test_404_and_unexpected_status():
    client, _, _ = make_client([FakeResponse(404), FakeResponse(418)])
    with pytest.raises(NotFoundError):
        client.match_detail("m")
    with pytest.raises(ApiError, match="418"):
        client.match_detail("m")


def test_error_messages_do_not_contain_credentials():
    client, _, _ = make_client([FakeResponse(401)])
    with pytest.raises(AuthError) as info:
        client.match_list(10)
    assert "aaa.bbb.ccc" not in str(info.value)
