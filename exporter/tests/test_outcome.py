"""outcome -> PGN result mapping.

The mapping in config/duolingo.json was verified on real data (279 matches),
and these tests pin down the *behaviour* that keeps it honest: listed values
map, anything else stops, and a result that contradicts a checkmate/stalemate
on the board or the match list's own player-relative result is rejected.
"""

from __future__ import annotations

import dataclasses

import pytest

from duochess.games import MISSING, Game
from duochess.moves import replay_uci
from duochess.pgn import (
    OutcomeError,
    check_result_against_board,
    check_result_against_summary,
    outcome_to_result,
    result_implied_by_board,
    result_implied_by_summary,
)
from duochess.settings import VALID_RESULTS


def test_config_mapping_is_well_formed(mapping):
    assert set(mapping.outcome_map.values()) <= VALID_RESULTS
    # Set after `survey` confirmed it on a real export; see the notes in config/duolingo.json.
    assert mapping.outcome_verified is True
    assert mapping.timestamp_fields[0] == "detail.match.moveTimestamps[0]"


@pytest.mark.parametrize("outcome, result", [("white", "1-0"), ("black", "0-1"), ("draw", "1/2-1/2")])
def test_mapped_values(mapping, outcome, result):
    assert outcome_to_result(outcome, mapping) == result


@pytest.mark.parametrize("outcome", ["win", "WHITE", "White", "", "loss", "aborted", "1-0"])
def test_unmapped_strings_raise_instead_of_star(mapping, outcome):
    with pytest.raises(OutcomeError, match="unmapped outcome"):
        outcome_to_result(outcome, mapping)


@pytest.mark.parametrize("outcome", [None, 1, True, {"winner": "white"}, ["white"]])
def test_non_string_outcomes_raise(mapping, outcome):
    with pytest.raises(OutcomeError, match="expected a string"):
        outcome_to_result(outcome, mapping)


def test_missing_outcome_raises(mapping):
    with pytest.raises(OutcomeError, match="no 'outcome'"):
        outcome_to_result(MISSING, mapping)


def test_mapping_comes_from_config(mapping):
    relative = dataclasses.replace(mapping, outcome_map={"win": "1-0"})
    assert outcome_to_result("win", relative) == "1-0"
    with pytest.raises(OutcomeError):
        outcome_to_result("white", relative)


def test_board_implies_result(games):
    assert result_implied_by_board(replay_uci(games["opera"]["uci"]).board) == "1-0"
    assert result_implied_by_board(replay_uci(games["fools_mate"]["uci"]).board) == "0-1"
    assert result_implied_by_board(replay_uci(games["loyd_stalemate"]["uci"]).board) == "1/2-1/2"
    assert result_implied_by_board(replay_uci(games["en_passant_castle"]["uci"]).board) is None


def test_contradiction_with_checkmate_is_rejected(games):
    board = replay_uci(games["fools_mate"]["uci"]).board   # Black mated White
    check_result_against_board("0-1", board)
    for wrong in ("1-0", "1/2-1/2"):
        with pytest.raises(OutcomeError, match="contradicts"):
            check_result_against_board(wrong, board)


def test_contradiction_with_stalemate_is_rejected(games):
    board = replay_uci(games["loyd_stalemate"]["uci"]).board
    check_result_against_board("1/2-1/2", board)
    with pytest.raises(OutcomeError, match="stalemate"):
        check_result_against_board("1-0", board)


# Every combination seen in the real export: (summary.userColor, summary.result, detail outcome).
@pytest.mark.parametrize(
    "color, result, outcome",
    [("white", "win", "white"), ("black", "win", "black"), ("white", "loss", "black"),
     ("black", "loss", "white"), ("white", "draw", "draw"), ("black", "draw", "draw")],
)
def test_observed_combinations_agree_with_the_mapping(mapping, color, result, outcome):
    assert result_implied_by_summary(result, color) == outcome_to_result(outcome, mapping)


@pytest.mark.parametrize(
    "result, color", [(MISSING, "white"), ("win", MISSING), ("won", "white"), ("win", "red"), (None, None)]
)
def test_summary_without_a_usable_result_implies_nothing(result, color):
    assert result_implied_by_summary(result, color) is None


def _game(color="white", result=MISSING, user_color=MISSING):
    return Game("m", color, (), "white", None, None, None, None, summary_result=result, summary_color=user_color)


def test_contradiction_with_the_match_list_is_rejected():
    check_result_against_summary("1-0", _game("white", "win", "white"))
    check_result_against_summary("0-1", _game("black", "win", "black"))
    check_result_against_summary("1-0", _game())                        # nothing stated: accepted
    with pytest.raises(OutcomeError, match="contradicts the match list"):
        check_result_against_summary("1-0", _game("white", "loss", "white"))
    with pytest.raises(OutcomeError, match="contradicts the match list"):
        check_result_against_summary("1-0", _game("black", "draw", "black"))


def test_user_color_must_match_player_color():
    with pytest.raises(OutcomeError, match="userColor"):
        check_result_against_summary("1-0", _game("white", "win", "black"))


def test_unfinished_board_accepts_any_result(games):
    board = replay_uci(games["en_passant_castle"]["uci"]).board   # e.g. resignation or timeout
    for result in VALID_RESULTS:
        check_result_against_board(result, board)
