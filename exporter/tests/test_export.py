"""Export loop: idempotency, schema stops, in-progress and 404 handling (no network)."""

from __future__ import annotations

import json

import pytest

from conftest import make_detail
from duochess.client import AuthError, DuolingoClient, RateLimiter
from duochess.export import run_export
from duochess.schema import SchemaError
from duochess.settings import Credentials
from fakes import FakeClock, FakeResponse, RoutedSession

CREDS = Credentials(user_id="123", user_id_source="test", jwt="x.y.z")


def client_for(routes):
    clock = FakeClock()
    session = RoutedSession(routes)
    client = DuolingoClient(CREDS, session=session, rate_limiter=RateLimiter(1.0, clock=clock, sleep=clock.sleep),
                            sleep=clock.sleep, log=lambda m: None)
    return client, session


def listing(*ids, **extra):
    return FakeResponse(200, {"matchHistory": [{"matchId": i, "opponentName": f"opp-{i}"} for i in ids], **extra})


def detail(match_id, moves, **kw):
    return FakeResponse(200, make_detail(match_id, moves, **kw))


def test_exports_envelopes_and_snapshot(store, mapping, games):
    fools = games["fools_mate"]["uci"]
    client, session = client_for({
        "/matches": listing("a", "b"),
        "/matches/a": detail("a", fools, outcome="black"),
        "/matches/b": detail("b", fools, outcome="black", color="black"),
    })
    report = run_export(client, store, mapping, limit=100, log=lambda m: None)
    assert (report.listed, report.fetched, report.already_present) == (2, 2, 0)

    env = json.loads(store.path_for("a").read_text(encoding="utf-8"))
    assert env["envelope_version"] == 1 and env["matchId"] == "a"
    assert env["summary"] == {"matchId": "a", "opponentName": "opp-a"}       # verbatim list entry
    assert env["detail"]["match"]["moveHistory"] == fools                     # verbatim detail
    assert len(list(store.history_dir.glob("*.json"))) == 1


def test_second_run_skips_existing_matches(store, mapping, games):
    fools = games["fools_mate"]["uci"]
    routes = {"/matches": listing("a"), "/matches/a": detail("a", fools, outcome="black")}
    client, _ = client_for(routes)
    run_export(client, store, mapping, log=lambda m: None)
    before = store.path_for("a").read_bytes()

    routes["/matches"] = listing("a", "b")
    routes["/matches/b"] = detail("b", fools, outcome="black")
    client, session = client_for(routes)
    report = run_export(client, store, mapping, log=lambda m: None)
    assert (report.already_present, report.fetched) == (1, 1)
    assert not any(url.endswith("/matches/a") for url in session.calls)    # not re-fetched
    assert store.path_for("a").read_bytes() == before                      # not rewritten


def test_schema_problem_stops_and_keeps_payload(store, mapping, games):
    fools = games["fools_mate"]["uci"]
    client, session = client_for({
        "/matches": listing("a", "b", "c"),
        "/matches/a": detail("a", fools, outcome="black"),
        "/matches/b": FakeResponse(200, {"game": {"moves": "e2e4 e7e5"}}),
        "/matches/c": detail("c", fools, outcome="black"),
    })
    with pytest.raises(SchemaError) as info:
        run_export(client, store, mapping, log=lambda m: None)
    assert "no 'match' object" in str(info.value)
    assert store.has("a") and not store.has("b") and not store.has("c")
    assert (store.invalid_dir / "b.json").is_file()
    assert not any(url.endswith("/matches/c") for url in session.calls)      # stopped at b


def test_list_schema_problem(store, mapping):
    client, _ = client_for({"/matches": FakeResponse(200, {"matches": []})})
    with pytest.raises(SchemaError, match="no 'matchHistory' key"):
        run_export(client, store, mapping, log=lambda m: None)


@pytest.mark.parametrize(
    "bad_detail, expected",
    [
        (make_detail("a", ["e2e4"], color="WHITE"), "playerColor"),
        (make_detail("a", "e2e4 e7e5"), "moveHistory is str"),
        (make_detail("a", ["e2e4", "e2e4"]), "does not replay"),
        (make_detail("zzz", ["e2e4"]), "was requested"),
        (make_detail("a", ["e2e4"], boardFen="8/8/8/8/8/8/8/8 w - - 0 1"), "boardFen"),
    ],
)
def test_detail_assumption_violations(store, mapping, bad_detail, expected):
    client, _ = client_for({"/matches": listing("a"), "/matches/a": FakeResponse(200, bad_detail)})
    with pytest.raises(SchemaError, match=expected):
        run_export(client, store, mapping, log=lambda m: None)


def test_finished_match_without_outcome_key(store, mapping):
    body = make_detail("a", ["e2e4"])
    del body["match"]["outcome"]
    client, _ = client_for({"/matches": listing("a"), "/matches/a": FakeResponse(200, body)})
    with pytest.raises(SchemaError, match="no 'outcome' key"):
        run_export(client, store, mapping, log=lambda m: None)


def test_in_progress_matches_are_not_saved(store, mapping):
    body = make_detail("a", ["e2e4"], status="active")
    del body["match"]["outcome"]
    client, _ = client_for({"/matches": listing("a"), "/matches/a": FakeResponse(200, body)})
    report = run_export(client, store, mapping, log=lambda m: None)
    assert report.in_progress == ["a"] and not store.has("a")


def test_404_is_reported_and_export_continues(store, mapping, games):
    client, _ = client_for({"/matches": listing("gone", "b"), "/matches/b": detail("b", games["fools_mate"]["uci"], outcome="black")})
    report = run_export(client, store, mapping, log=lambda m: None)
    assert report.not_found == ["gone"] and store.has("b")


def test_auth_failure_propagates(store, mapping):
    client, _ = client_for({"/matches": FakeResponse(401)})
    with pytest.raises(AuthError):
        run_export(client, store, mapping, log=lambda m: None)
    assert not store.raw_dir.exists()


def test_truncation_warning_and_duplicates(store, mapping, games):
    fools = games["fools_mate"]["uci"]
    client, _ = client_for({"/matches": listing("a", "a"), "/matches/a": detail("a", fools, outcome="black")})
    report = run_export(client, store, mapping, limit=2, log=lambda m: None)
    assert report.possibly_truncated and report.duplicate_ids == 1 and report.fetched == 1
    assert "WARNING" in report.summary()


@pytest.mark.parametrize(
    "extra, expect",
    [
        ({"hasMore": True}, "hasMore=true"),
        ({"nextCursor": "abc"}, "nextCursor is set"),
        ({"totalMatches": 7}, "totalMatches=7 > 1 listed"),
        ({"hasMore": False, "nextCursor": None, "totalMatches": 1}, None),   # complete list
        ({"userId": 123}, None),                                             # unrelated key
        ({"paginationToken": "tok"}, "paginationToken is set"),
        ({"paginationToken": None, "record": {"wins": 1, "draws": 0, "losses": 0}}, None),   # as observed
        ({"record": {"wins": 2, "draws": 1, "losses": 3}}, "record has 6 games > 1 listed"),
        ({"record": {"wins": "2", "draws": 1, "losses": 3}}, None),          # not counts: ignored
    ],
)
def test_pagination_hints(store, mapping, games, extra, expect):
    client, _ = client_for({"/matches": listing("a", **extra),
                            "/matches/a": detail("a", games["fools_mate"]["uci"], outcome="black")})
    report = run_export(client, store, mapping, log=lambda m: None)
    assert report.extra_list_keys == sorted(extra)
    if expect is None:
        assert report.pagination_hints == [] and "paginated" not in report.summary()
    else:
        assert report.pagination_hints == [expect] and "looks paginated" in report.summary()
    assert report.fetched == 1     # export still proceeds; the warning is for the user


def test_max_new_limits_fetches(store, mapping, games):
    fools = games["fools_mate"]["uci"]
    client, session = client_for({
        "/matches": listing("a", "b", "c"),
        **{f"/matches/{i}": detail(i, fools, outcome="black") for i in "abc"},
    })
    report = run_export(client, store, mapping, max_new=2, log=lambda m: None)
    assert report.fetched == 2 and len(session.calls) == 3


def test_unsafe_match_ids_get_safe_filenames(store):
    for unsafe in ("../../etc/passwd", "a/b", "a\\b", "CON:", ".hidden", "x" * 300, "ünï"):
        path = store.path_for(unsafe)
        assert path.parent == store.raw_dir
        assert all(ch.isalnum() or ch in "~." for ch in path.name)
    assert store.path_for("abc-123_X.y").name == "abc-123_X.y.json"


def test_match_id_filenames_do_not_collide(store):
    ids = ["a/b", "a~2Fb", "a%2Fb", "~612f62", "612f62", "a_b", "a-b"]
    assert len({store.path_for(i) for i in ids}) == len(ids)
