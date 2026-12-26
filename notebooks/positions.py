"""What can be read from a position without an engine: what a capture wins, what is
threatened, and why a costly move went wrong. Used by chess_insights.py.

Values are in pawns: a knight is 3, a queen 9.
"""

from __future__ import annotations

from typing import NamedTuple

import chess

PIECE_VALUE = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 0}
MATE = 100      # more than any capture


def board_at(epd: str) -> chess.Board:
    return chess.Board(f"{epd} 0 1")


def moving_piece(board: chess.Board, move: chess.Move) -> chess.PieceType:
    piece = board.piece_type_at(move.from_square)
    if piece is None:
        raise ValueError(f"no piece to move: {move.uci()} in {board.fen()}")
    return piece


def captured(board: chess.Board, move: chess.Move) -> int:
    """The value of the piece a move takes, in pawns."""
    if not board.is_capture(move):
        return 0
    return PIECE_VALUE[board.piece_type_at(move.to_square) or chess.PAWN]         # empty square: en passant


def material_won(board: chess.Board, move: chess.Move) -> int:
    """What a move wins, in pawns, once both sides have taken back on that square as long as it pays."""
    won = captured(board, move)
    if not won:
        return 0
    board.push(move)
    replies = board.generate_legal_captures(to_mask=chess.BB_SQUARES[move.to_square])
    reply = min(replies, key=lambda m: PIECE_VALUE[moving_piece(board, m)], default=None)
    won -= max(0, material_won(board, reply)) if reply else 0
    board.pop()
    return won


def best_capture(board: chess.Board) -> int:
    """The most any capture wins."""
    return max((material_won(board, m) for m in board.generate_legal_captures()), default=0)


def can_mate(board: chess.Board) -> bool:
    for move in board.legal_moves:
        if board.gives_check(move):
            board.push(move)
            mate = board.is_checkmate()
            board.pop()
            if mate:
                return True
    return False


def forced_gain(board: chess.Board, move: chess.Move, enough: int) -> int:
    """What a move wins against every answer: its own capture and one more, or MATE. Stops below `enough`."""
    first = captured(board, move)
    board.push(move)
    least = MATE if board.is_checkmate() else None
    for answer in sorted(board.legal_moves, key=lambda m: -captured(board, m)):   # the answers that spoil most come first
        back = material_won(board, answer)
        board.push(answer)
        gain = MATE if can_mate(board) else first - back + best_capture(board)
        board.pop()
        least = gain if least is None else min(least, gain)
        if least < enough:
            break
    board.pop()
    return least or 0


def skip_turn(board: chess.Board) -> chess.Board:
    """The same position with the other side to move: what it could do is what it threatens."""
    other = board.copy(stack=False)
    other.turn, other.ep_square = not board.turn, None
    return other


# --------------------------------------------------------------------------
# Why a costly move went wrong
# --------------------------------------------------------------------------


class Why(NamedTuple):
    cause: str                          # an id from CAUSES
    lost: int = 0                       # what the reply wins, in pawns
    reply: chess.Move | None = None     # the reply that shows it


# id: title, what it means, the question that catches it, what to practise
CAUSES = {
    "threat": ("Overlooked a threat", "the reply was already threatened before the move, and a better move would have dealt with it",
               "What did the last move attack? What would my opponent do if I passed?", "defensiveMove"),
    "onto": ("Moved into an attack", "the piece went to a square where it could be taken",
             "Who can take on the square I am moving to?", "hangingPiece"),
    "trade": ("Miscounted an exchange", "it took something, but lost more than it won",
              "If they take back, who is ahead when it is over?", "hangingPiece"),
    "unguarded": ("Left something unguarded", "the move took a defender away or opened a line to a piece",
                  "What was this piece doing where it stood?", "deflection"),
    "tactic": ("Walked into a fork, pin or trap", "the reply makes a threat that no answer stops",
               "Which check or capture hits two things at once?", "fork"),
    "king": ("Let the king be mated", "the move allowed a forced mate that was not there before",
             "Which checks does my opponent have after this?", "mateIn2"),
    "chance": ("Missed an own chance", "a capture, a tactic or a mate was there and was not played",
               "What can I take or check right now?", "advantage"),
    "draw": ("Gave a draw away", "stalemate, or too few pieces left to win", "Does my opponent have a legal move after this?", "endgame"),
    "other": ("Other", "slower play, or a tactic too deep for these rules", "", ""),
}


def why_costly(epd: str, played: str, best: str | None, reply: str | None, *, mate: float = 0, reply_mate: float = 0,
               missed: bool = False, tactic: int = 2) -> Why:
    """The cause of a costly move, judged by the opponent's best reply.

    `mate` and `reply_mate` are forced mates (in moves, > 0) for the mover before the move and for the opponent
    after it; `missed`: the move has the label "miss"; `tactic`: the least a fork or pin has to win, in pawns.
    """
    before, move = board_at(epd), chess.Move.from_uci(played)
    taken = captured(before, move)
    after = before.copy()
    after.push(move)
    if after.is_stalemate() or after.is_insufficient_material():
        return Why("draw")
    if mate > 0:
        return Why("chance")
    if not reply or not best:
        return Why("other")
    answer, better = chess.Move.from_uci(reply), chess.Move.from_uci(best)
    # With the king in check there is no passing the turn: threats are then judged by what attacks what.
    passed = None if before.is_check() else skip_turn(before)
    if reply_mate > 0:
        there = passed is not None and answer in passed.legal_moves and forced_gain(passed, answer, MATE) == MATE
        return Why("threat" if there else "king", MATE, answer)

    improved = before.copy()
    improved.push(better)
    kept = best_capture(improved) - captured(before, better)       # what the opponent can win even after the better move
    chance = material_won(before, better)
    others = sorted((m for m in after.generate_legal_captures() if m != answer), key=lambda m: -material_won(after, m))
    for capture in (answer, *others):
        lost = material_won(after, capture) - taken
        if lost >= (1 if capture == answer else tactic) and lost > kept and not (missed and chance >= lost):
            return Why(_how_it_was_lost(before, passed, move, capture, taken, lost), lost, capture)

    won = forced_gain(after, answer, tactic + taken) - taken
    if won >= tactic and won > chance and not missed:
        still = answer in improved.legal_moves and forced_gain(improved, answer, tactic) - captured(before, better) >= won
        if not still:
            there = passed is not None and answer in passed.legal_moves and forced_gain(passed, answer, won) >= won
            return Why("threat" if there else "tactic", won, answer)
    if missed or chance > 0 or forced_gain(before, better, tactic) >= tactic:
        return Why("chance")
    return Why("other")


def _how_it_was_lost(before: chess.Board, passed: chess.Board | None, move: chess.Move, capture: chess.Move, taken: int, lost: int) -> str:
    """The cause when the opponent can simply take something."""
    square, us = capture.to_square, before.turn
    if move.to_square == square:
        return "trade" if taken else "onto"
    guarded = move.from_square in before.attackers(us, square)
    if passed is not None:
        there = capture in passed.legal_moves and material_won(passed, capture) >= lost
    else:
        there = capture.from_square in before.attackers(not us, square) and not guarded
    return "threat" if there else "unguarded"


def was_threatened(epd: str, move: chess.Move, value: int) -> bool:
    """Could the side to move have done this, for as much, already here?"""
    board = board_at(epd)
    if move not in board.legal_moves:
        return False
    return (forced_gain(board, move, value) if value == MATE or not board.is_capture(move) else material_won(board, move)) >= value
