from __future__ import annotations

from datetime import datetime, timezone

import pytest

from conftest import make_envelope
from duochess.games import MISSING, extract_timestamp, game_from_envelope, get_path, parse_timestamp

T = datetime(2025, 1, 1, 10, 0, 0, tzinfo=timezone.utc)


@pytest.mark.parametrize(
    "value",
    [1735725600, 1735725600000, 1735725600000000, 1735725600.0, "1735725600000",
     "2025-01-01T10:00:00Z", "2025-01-01T10:00:00+00:00", "2025-01-01T11:00:00+01:00", "2025-01-01T10:00:00"],
)
def test_parse_timestamp_variants(value):
    assert parse_timestamp(value) == T


@pytest.mark.parametrize("value", [None, True, 0, 42, 1500, "", "soon", "2025-13-01", 10**20, -5, [], {}])
def test_parse_timestamp_rejects_non_timestamps(value):
    assert parse_timestamp(value) is None


def test_get_path():
    env = {"detail": {"match": {"outcome": "white", "nested": {"x": None}}}}
    assert get_path(env, "detail.match.outcome") == "white"
    assert get_path(env, "detail.match.nested.x") is None
    assert get_path(env, "detail.match.missing") is MISSING
    assert get_path(env, "detail.match.outcome.deeper") is MISSING


def test_extract_timestamp_uses_first_configured_field():
    env = make_envelope("m", [], summary={"createdAt": "2024-05-05T00:00:00Z"}, startTime=1735725600000)
    assert extract_timestamp(env, ("detail.match.startTime", "summary.createdAt")) == (T, "detail.match.startTime")
    assert extract_timestamp(env, ("summary.createdAt", "detail.match.startTime"))[1] == "summary.createdAt"
    assert extract_timestamp(env, ("detail.match.nope",)) == (None, None)


def test_extract_timestamp_skips_unparseable_values():
    env = make_envelope("m", [], startTime="garbage", endTime=1735725600)
    assert extract_timestamp(env, ("detail.match.startTime", "detail.match.endTime")) == (T, "detail.match.endTime")


def test_game_from_envelope(mapping, games):
    env = make_envelope("abc", games["fools_mate"]["uci"], color="black", outcome="black",
                        summary={"opponentName": "  Rival  "}, startTime=1735725600)
    g = game_from_envelope(env, mapping)
    assert (g.match_id, g.player_color, g.outcome, g.opponent_name) == ("abc", "black", "black", "Rival")
    assert g.moves == tuple(games["fools_mate"]["uci"])
    assert g.timestamp == T and g.timestamp_field == "detail.match.startTime"


def test_game_from_envelope_without_outcome(mapping):
    env = make_envelope("abc", [])
    del env["detail"]["match"]["outcome"]
    assert game_from_envelope(env, mapping).outcome is MISSING
