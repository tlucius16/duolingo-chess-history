"""Replaying Duolingo's UCI ``moveHistory`` with python-chess."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable

import chess

# Standard UCI long algebraic: from-square, to-square, optional promotion piece.
# Castling is the king's two-square move (e1g1), as in the UCI protocol.
UCI_RE = re.compile(r"^[a-h][1-8][a-h][1-8][qrbn]?$")


class MoveError(ValueError):
    """A move string is malformed or illegal in the position it is played from."""

    def __init__(self, ply: int, uci: object, reason: str, fen: str) -> None:
        self.ply, self.uci, self.reason, self.fen = ply, uci, reason, fen
        super().__init__(f"ply {ply} ({uci!r}): {reason} in position {fen}")


@dataclass(frozen=True)
class Replay:
    board: chess.Board      # final position, with the full move stack
    san: tuple[str, ...]    # SAN of each move, in order


def replay_uci(moves: Iterable[object], start_fen: str = chess.STARTING_FEN) -> Replay:
    """Play *moves* from *start_fen*, rejecting anything that is not a legal UCI move."""
    board = chess.Board(start_fen)
    san: list[str] = []
    for ply, uci in enumerate(moves, start=1):
        if not isinstance(uci, str) or not UCI_RE.match(uci):
            raise MoveError(ply, uci, "not a UCI move string", board.fen())
        move = chess.Move.from_uci(uci)
        if move not in board.legal_moves:
            raise MoveError(ply, uci, "illegal move", board.fen())
        if board.is_castling(move) and abs(move.to_square - move.from_square) != 2:
            # python-chess also accepts Chess960-style king-takes-rook (e1h1) here.
            raise MoveError(ply, uci, "illegal move (castling must be the king's two-square move)", board.fen())
        san.append(board.san(move))
        board.push(move)
    return Replay(board=board, san=tuple(san))


def same_position(board: chess.Board, fen: str) -> bool:
    """Compare piece placement and side to move with a (possibly partial) FEN."""
    fields = fen.split()
    if not fields:
        return False
    if board.board_fen() != fields[0]:
        return False
    if len(fields) > 1 and fields[1] != ("w" if board.turn == chess.WHITE else "b"):
        return False
    return True
