"""PGN generation: Seven Tag Roster, names, dates, games.pgn."""

from __future__ import annotations

import io
from datetime import datetime, timezone

import chess.pgn
import pytest

from conftest import make_envelope
from duochess.games import game_from_envelope
from duochess.moves import MoveError
from duochess.pgn import PgnBuildError, OutcomeError, build_game, clean_tag, export_pgn, pgn_date, render
from duochess.store import atomic_write_json

STR = ["Event", "Site", "Date", "Round", "White", "Black", "Result"]


def pgn_for(envelope, mapping, username="me_user"):
    return render(build_game(game_from_envelope(envelope, mapping), mapping, username))


def tags(text: str) -> dict:
    return dict(chess.pgn.read_headers(io.StringIO(text)))


def test_seven_tag_roster_comes_first_in_order(games, mapping):
    env = make_envelope("m1", games["opera"]["uci"], color="white", outcome="white",
                        summary={"opponentName": "Oscar"}, moveTimestamps=[1735725600000, 1735725601000])
    text = pgn_for(env, mapping)
    lines = text.splitlines()
    assert [line.split()[0][1:] for line in lines[:7]] == STR
    assert lines[:7] == [
        '[Event "Duolingo Chess"]',
        '[Site "https://www.duolingo.com"]',
        '[Date "2025.01.01"]',
        '[Round "-"]',
        '[White "me_user"]',
        '[Black "Oscar"]',
        '[Result "1-0"]',
    ]
    t = tags(text)
    assert t["DuolingoMatchId"] == "m1" and t["PlyCount"] == "33"
    assert t["UTCDate"] == "2025.01.01" and t["UTCTime"] == "10:00:00"


def test_player_types_and_bot_id(games, mapping):
    env = make_envelope("b1", games["fools_mate"]["uci"], color="black", outcome="black",
                        summary={"opponentType": "bot", "opponentName": None, "result": "win", "userColor": "black"})
    env["detail"]["opponentId"] = "neural-bot-450"
    t = tags(pgn_for(env, mapping))
    assert (t["White"], t["Black"]) == ("Duolingo bot neural-bot-450", "me_user")
    assert (t["WhiteType"], t["BlackType"]) == ("program", "human")
    assert t["DuolingoBot"] == "neural-bot-450"

    env = make_envelope("p1", games["fools_mate"]["uci"], color="white", outcome="black",
                        summary={"opponentType": "pvp", "opponentName": "Rival", "opponentId": "123"})
    env["detail"]["opponentId"] = "123"
    t = tags(pgn_for(env, mapping))
    assert (t["WhiteType"], t["BlackType"]) == ("human", "human")
    assert "DuolingoBot" not in t                 # another person's account id stays out of the PGN

    t = tags(pgn_for(make_envelope("u1", games["fools_mate"]["uci"], outcome="black"), mapping))
    assert "WhiteType" not in t and "BlackType" not in t      # type unknown: no tag


def test_movetext_and_result_token(games, mapping):
    env = make_envelope("m2", games["fools_mate"]["uci"], color="black", outcome="black")
    text = pgn_for(env, mapping)
    assert text.rstrip().endswith("1. f3 e5 2. g4 Qh4# 0-1")
    game = chess.pgn.read_game(io.StringIO(text))           # round-trips through a PGN reader
    assert [m.uci() for m in game.mainline_moves()] == games["fools_mate"]["uci"]
    assert game.headers["Result"] == "0-1"


@pytest.mark.parametrize("color, white, black", [("white", "me_user", "Rival"), ("black", "Rival", "me_user")])
def test_names_follow_player_color(games, mapping, color, white, black):
    env = make_envelope("m3", games["en_passant_castle"]["uci"], color=color, outcome="draw",
                        summary={"opponentName": "Rival"})
    t = tags(pgn_for(env, mapping))
    assert (t["White"], t["Black"]) == (white, black)


def test_unknown_names_use_pgn_question_mark(games, mapping):
    env = make_envelope("m4", games["en_passant_castle"]["uci"], outcome="draw")
    t = tags(pgn_for(env, mapping, username=None))
    assert t["White"] == "?" and t["Black"] == "?"


def test_opponent_name_falls_back_to_detail(games, mapping):
    env = make_envelope("m5", games["en_passant_castle"]["uci"], outcome="draw", opponentName="FromDetail")
    assert tags(pgn_for(env, mapping))["Black"] == "FromDetail"


def test_tag_values_are_sanitised_and_escaped(games, mapping):
    env = make_envelope("m6", games["en_passant_castle"]["uci"], outcome="draw",
                        summary={"opponentName": 'Evil "Name"\n[Result "1-0"]'})
    text = pgn_for(env, mapping)
    assert '[Black "Evil \\"Name\\" [Result \\"1-0\\"]"]' in text
    assert tags(text)["Result"] == "1/2-1/2"
    assert clean_tag("  a\tb\x00c  ") == "a b c"
    assert clean_tag("   ") == "?"


def test_date_formats():
    assert pgn_date(datetime(2025, 3, 9, tzinfo=timezone.utc)) == "2025.03.09"
    assert pgn_date(None) == "????.??.??"


def test_missing_timestamp_gives_unknown_date(games, mapping):
    env = make_envelope("m7", games["fools_mate"]["uci"], outcome="black")
    t = tags(pgn_for(env, mapping))
    assert t["Date"] == "????.??.??" and "UTCDate" not in t


def test_end_condition_tag(games, mapping):
    env = make_envelope("m8", games["en_passant_castle"]["uci"], outcome="white", endCondition="resign")
    assert tags(pgn_for(env, mapping))["DuolingoEndCondition"] == "resign"


def test_build_rejects_bad_data(games, mapping):
    with pytest.raises(OutcomeError):
        pgn_for(make_envelope("x", games["fools_mate"]["uci"], outcome="win"), mapping)
    with pytest.raises(OutcomeError, match="contradicts"):
        pgn_for(make_envelope("x", games["fools_mate"]["uci"], outcome="white"), mapping)
    with pytest.raises(MoveError):
        pgn_for(make_envelope("x", ["e2e5"], outcome="white"), mapping)
    # A resignation proves nothing on the board, but the match list says who won.
    resigned = make_envelope("x", games["en_passant_castle"]["uci"], color="black", outcome="white",
                             summary={"result": "win", "userColor": "black"})
    with pytest.raises(OutcomeError, match="match list"):
        pgn_for(resigned, mapping)


def test_games_pgn_from_synthetic_store(synthetic_store, mapping, tmp_path):
    out = tmp_path / "games.pgn"
    report = export_pgn(synthetic_store, mapping, out, username="me_user")
    assert report.written == 5 and not report.errors and report.without_date == 0
    with out.open(encoding="utf-8") as fh:
        parsed = []
        while (g := chess.pgn.read_game(fh)) is not None:
            parsed.append(g)
    assert [g.headers["DuolingoMatchId"] for g in parsed] == [
        "synthetic-opera", "synthetic-fools", "synthetic-stalemate", "synthetic-castle", "synthetic-promo",
    ]  # oldest first
    assert [g.headers["Result"] for g in parsed] == ["1-0", "0-1", "1/2-1/2", "1-0", "1-0"]
    assert all(not g.errors for g in parsed)
    assert parsed[2].headers["White"] == "?" and parsed[2].headers["Black"] == "me_user"
    assert parsed[0].headers["Black"] == "Duolingo bot stockfish-difficulty-5"
    assert parsed[0].headers["BlackType"] == "program" and parsed[1].headers["BlackType"] == "human"
    assert parsed[0].headers["Date"] == "2025.01.01"


def test_games_pgn_not_written_when_any_game_fails(synthetic_store, mapping, tmp_path, games):
    bad = make_envelope("bad", games["fools_mate"]["uci"], outcome="victory")
    atomic_write_json(synthetic_store.path_for("bad"), bad)
    out = tmp_path / "games.pgn"
    with pytest.raises(PgnBuildError) as info:
        export_pgn(synthetic_store, mapping, out)
    assert info.value.errors[0][0] == "bad" and "victory" in info.value.errors[0][1]
    assert not out.exists()

    report = export_pgn(synthetic_store, mapping, out, allow_errors=True)
    assert report.written == 5 and len(report.errors) == 1 and out.exists()
