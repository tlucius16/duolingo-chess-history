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


def test_get_path_indexes_lists():
    env = {"detail": {"match": {"moveTimestamps": [10, 20, 30], "grid": [[1, 2], [3, 4]], "empty": []}}}
    assert get_path(env, "detail.match.moveTimestamps[0]") == 10
    assert get_path(env, "detail.match.moveTimestamps[-1]") == 30
    assert get_path(env, "detail.match.grid[1][0]") == 3
    assert get_path(env, "detail.match.moveTimestamps[3]") is MISSING
    assert get_path(env, "detail.match.moveTimestamps[-4]") is MISSING
    assert get_path(env, "detail.match.empty[0]") is MISSING
    assert get_path(env, "detail.match[0]") is MISSING                  # not a list
    assert get_path(env, "detail.match.nope[0]") is MISSING
    for bad in ("detail.match.moveTimestamps[x]", "detail.[0]", "detail.match.moveTimestamps[0"):
        with pytest.raises(ValueError):
            get_path(env, bad)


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
                        summary={"opponentName": "  Rival  ", "opponentType": "pvp", "opponentId": 77,
                                 "result": "win", "userColor": "black"},
                        moveTimestamps=[1735725600000, 1735725605000, 1735725610000, 1735725615000])
    g = game_from_envelope(env, mapping)
    assert (g.match_id, g.player_color, g.outcome, g.opponent_name) == ("abc", "black", "black", "Rival")
    assert g.moves == tuple(games["fools_mate"]["uci"])
    assert g.timestamp == T and g.timestamp_field == "detail.match.moveTimestamps[0]"
    assert (g.opponent_type, g.summary_result, g.summary_color) == ("pvp", "win", "black")
    assert g.opponent_id is None             # only string ids are kept


def test_placeholder_zero_timestamps_are_skipped(mapping):
    # Seen in real data: the first entries of moveTimestamps can be 0.
    env = make_envelope("z", [], moveTimestamps=[0, 0, 1735725600000, 1735725610000])
    g = game_from_envelope(env, mapping)
    assert g.timestamp == T and g.timestamp_field == "detail.match.moveTimestamps[2]"


def test_bots_are_named_by_their_model_id(mapping):
    # As Duolingo sends it: no name or id in the list, the model id in detail.opponentId.
    env = make_envelope("b", [], summary={"opponentType": "bot", "opponentName": None, "opponentId": None})
    env["detail"]["opponentId"] = "neural-bot-450"
    g = game_from_envelope(env, mapping)
    assert (g.opponent_type, g.opponent_id) == ("bot", "neural-bot-450")
    assert g.opponent_name == "Duolingo bot neural-bot-450"


def test_people_without_a_name_stay_unnamed(mapping):
    env = make_envelope("p", [], summary={"opponentType": "pvp", "opponentName": None, "opponentId": "123"})
    g = game_from_envelope(env, mapping)
    assert g.opponent_name is None and g.opponent_id == "123"


def test_game_without_list_entry_fields(mapping):
    env = make_envelope("old", [])
    g = game_from_envelope(env, mapping)
    assert g.summary_result is MISSING and g.summary_color is MISSING and g.opponent_type is None
    assert g.timestamp is None and g.timestamp_field is None


def test_game_from_envelope_without_outcome(mapping):
    env = make_envelope("abc", [])
    del env["detail"]["match"]["outcome"]
    assert game_from_envelope(env, mapping).outcome is MISSING
