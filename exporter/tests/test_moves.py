"""UCI moveHistory parsing (replay with legality checks)."""

from __future__ import annotations

import chess
import pytest

from duochess.moves import MoveError, replay_uci, same_position


@pytest.mark.parametrize("name", ["opera", "fools_mate", "loyd_stalemate", "en_passant_castle", "promotions"])
def test_replay_matches_reference_san(games, name):
    game = games[name]
    replay = replay_uci(game["uci"])
    assert list(replay.san) == game["san"]
    assert replay.board.fen() == game["final_fen"]


def test_special_moves_are_parsed(games):
    assert "O-O-O" in replay_uci(games["opera"]["uci"]).san          # e1c1
    san = replay_uci(games["en_passant_castle"]["uci"]).san
    assert "exd6" in san and san.count("O-O") == 2                   # e5d6 e.p., e8g8, e1g1
    san = replay_uci(games["promotions"]["uci"]).san
    assert "bxa8=Q" in san and "hxg8=N" in san                       # b7a8q, h7g8n


def test_terminal_positions(games):
    assert replay_uci(games["opera"]["uci"]).board.is_checkmate()
    assert replay_uci(games["loyd_stalemate"]["uci"]).board.is_stalemate()


def test_empty_history_is_the_start_position():
    replay = replay_uci([])
    assert replay.san == () and replay.board.fen() == chess.STARTING_FEN


@pytest.mark.parametrize(
    "moves, bad_ply, reason",
    [
        (["e2e5"], 1, "illegal"),                       # pawn cannot jump three squares
        (["e2e4", "e2e4"], 2, "illegal"),               # square is empty now
        (["e7e5"], 1, "illegal"),                       # black piece on white's turn
        (["E2E4"], 1, "not a UCI"),                     # uppercase squares
        (["e2-e4"], 1, "not a UCI"),                    # not UCI syntax
        (["0000"], 1, "not a UCI"),                     # null move
        (["e2e4", "e7e5", "g1f3", "b8c6", "f1c4", "g8f6", "e1h1"], 7, "illegal"),  # king-takes-rook castling
        ([42], 1, "not a UCI"),                         # not a string
        (["a2a4", "b7b5", "a4b5", "a7a6", "b5a6", "c8b7", "a6b7", "b8c6", "b7a8Q"], 9, "not a UCI"),  # uppercase promo
        (["a2a4", "b7b5", "a4b5", "a7a6", "b5a6", "c8b7", "a6b7", "b8c6", "b7a8"], 9, "illegal"),    # promotion piece missing
        (["a2a4", "b7b5", "a4b5", "a7a6", "b5a6", "c8b7", "a6b7", "b8c6", "b7a8k"], 9, "not a UCI"),  # king promotion
    ],
)
def test_rejects_bad_moves(moves, bad_ply, reason):
    with pytest.raises(MoveError) as info:
        replay_uci(moves)
    assert info.value.ply == bad_ply
    assert reason in info.value.reason


def test_same_position_accepts_partial_fen(games):
    board = replay_uci(games["fools_mate"]["uci"]).board
    full = games["fools_mate"]["final_fen"]
    assert same_position(board, full)
    assert same_position(board, full.split()[0])
    assert not same_position(board, full.replace(" w ", " b "))
    assert not same_position(board, chess.STARTING_FEN)
