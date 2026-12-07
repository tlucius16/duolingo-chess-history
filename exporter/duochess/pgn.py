"""PGN generation: outcome -> result mapping, Seven Tag Roster, games.pgn."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

import chess
import chess.pgn

from .games import MISSING, Game, game_from_envelope
from .moves import MoveError, replay_uci
from .settings import Mapping
from .store import RawStore, atomic_write_text

DRAW = "1/2-1/2"
UNKNOWN = "?"  # PGN's marker for an unknown tag value
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]+")


class OutcomeError(ValueError):
    """An outcome value is unmapped, or contradicts the final position."""


class PgnBuildError(Exception):
    def __init__(self, errors: list[tuple[str, str]]) -> None:
        self.errors = errors
        listing = "\n".join(f"  - {mid}: {msg}" for mid, msg in errors[:25])
        more = f"\n  ... and {len(errors) - 25} more" if len(errors) > 25 else ""
        super().__init__(f"{len(errors)} match(es) could not be converted:\n{listing}{more}")


# --------------------------------------------------------------------------
# outcome -> result
# --------------------------------------------------------------------------


def outcome_to_result(outcome: Any, mapping: Mapping) -> str:
    """Map Duolingo's ``outcome`` to a PGN result. Unknown values raise; never '*'."""
    if outcome is MISSING:
        raise OutcomeError("match has no 'outcome' field")
    if not isinstance(outcome, str):
        raise OutcomeError(f"outcome is {type(outcome).__name__} {outcome!r}, expected a string")
    try:
        return mapping.outcome_map[outcome]
    except KeyError:
        known = ", ".join(repr(k) for k in mapping.outcome_map)
        raise OutcomeError(
            f"unmapped outcome value {outcome!r} (mapped: {known}); "
            "add it to config/duolingo.json after checking `survey`"
        ) from None


def result_implied_by_board(board: chess.Board) -> str | None:
    """The only possible result when the final position is checkmate or stalemate."""
    if board.is_checkmate():
        return "0-1" if board.turn == chess.WHITE else "1-0"
    if board.is_stalemate():
        return DRAW
    return None


def check_result_against_board(result: str, board: chess.Board) -> None:
    implied = result_implied_by_board(board)
    if implied is not None and implied != result:
        state = "checkmate" if board.is_checkmate() else "stalemate"
        raise OutcomeError(
            f"mapped result {result} contradicts the final position ({state}, so {implied}); "
            "the outcome mapping in config/duolingo.json is probably wrong"
        )


def result_implied_by_summary(summary_result: Any, summary_color: Any) -> str | None:
    """Result implied by the match list's own player-relative ``result`` + ``userColor``."""
    if summary_result == "draw":
        return DRAW
    if summary_result in ("win", "loss") and summary_color in ("white", "black"):
        white_won = (summary_result == "win") == (summary_color == "white")
        return "1-0" if white_won else "0-1"
    return None


def check_result_against_summary(result: str, game: Game) -> None:
    """The list entry states the result from the player's side; it must agree."""
    if game.summary_color not in (MISSING, None) and game.summary_color != game.player_color:
        raise OutcomeError(
            f"match list says userColor {game.summary_color!r} but the match says playerColor {game.player_color!r}"
        )
    implied = result_implied_by_summary(game.summary_result, game.summary_color)
    if implied is not None and implied != result:
        raise OutcomeError(
            f"mapped result {result} contradicts the match list's result {game.summary_result!r} "
            f"as {game.summary_color} (so {implied}); the outcome mapping is probably wrong"
        )


# --------------------------------------------------------------------------
# Tags
# --------------------------------------------------------------------------


def pgn_date(dt: datetime | None) -> str:
    return dt.strftime("%Y.%m.%d") if dt is not None else "????.??.??"


def clean_tag(value: str | None) -> str:
    """Single-line tag value; quoting/escaping is left to python-chess."""
    if value is None:
        return UNKNOWN
    cleaned = " ".join(_CONTROL_RE.sub(" ", value).split())
    return cleaned or UNKNOWN


def player_names(game: Game, username: str | None) -> tuple[str, str]:
    me, opponent = clean_tag(username), clean_tag(game.opponent_name)
    return (me, opponent) if game.player_color == "white" else (opponent, me)


def build_game(game: Game, mapping: Mapping, username: str | None) -> chess.pgn.Game:
    replay = replay_uci(game.moves)
    result = outcome_to_result(game.outcome, mapping)
    check_result_against_board(result, replay.board)
    check_result_against_summary(result, game)

    white, black = player_names(game, username)
    pgn_game = chess.pgn.Game.from_board(replay.board)
    headers = pgn_game.headers
    # Seven Tag Roster, in the order the PGN standard requires.
    headers["Event"] = "Duolingo Chess"
    headers["Site"] = "https://www.duolingo.com"
    headers["Date"] = pgn_date(game.timestamp)
    headers["Round"] = "-"
    headers["White"] = white
    headers["Black"] = black
    headers["Result"] = result
    # Supplemental tags.
    if game.timestamp is not None:
        headers["UTCDate"] = game.timestamp.strftime("%Y.%m.%d")
        headers["UTCTime"] = game.timestamp.strftime("%H:%M:%S")
    if game.opponent_type in ("bot", "pvp"):
        me, them = ("White", "Black") if game.player_color == "white" else ("Black", "White")
        headers[f"{me}Type"] = "human"
        headers[f"{them}Type"] = "program" if game.opponent_type == "bot" else "human"
    headers["PlyCount"] = str(len(game.moves))
    headers["DuolingoMatchId"] = clean_tag(game.match_id)
    if game.opponent_type == "bot" and game.opponent_id:
        headers["DuolingoBot"] = clean_tag(game.opponent_id)
    if game.end_condition:
        headers["DuolingoEndCondition"] = clean_tag(game.end_condition)
    return pgn_game


def render(pgn_game: chess.pgn.Game) -> str:
    exporter = chess.pgn.StringExporter(headers=True, variations=False, comments=False)
    return pgn_game.accept(exporter)


# --------------------------------------------------------------------------
# games.pgn
# --------------------------------------------------------------------------


@dataclass
class PgnReport:
    written: int = 0
    out_path: Path | None = None
    outcome_values: Counter = field(default_factory=Counter)
    without_date: int = 0
    timestamp_fields: Counter = field(default_factory=Counter)
    errors: list[tuple[str, str]] = field(default_factory=list)


def export_pgn(
    store: RawStore,
    mapping: Mapping,
    out_path: Path,
    *,
    username: str | None = None,
    allow_errors: bool = False,
    log: Callable[[str], None] = print,
) -> PgnReport:
    """Write every stored match to one PGN file, oldest first.

    If any match fails (illegal move, unmapped or contradictory outcome), no
    file is written and PgnBuildError lists them, unless allow_errors is set.
    """
    report = PgnReport(out_path=out_path)
    built: list[tuple[tuple, str]] = []
    for path, envelope in store.iter_envelopes():
        match_id = str(envelope.get("matchId", path.stem))
        try:
            game = game_from_envelope(envelope, mapping)
            report.outcome_values[repr(game.outcome) if game.outcome is not MISSING else "<missing>"] += 1
            pgn_game = build_game(game, mapping, username)
        except (MoveError, OutcomeError, KeyError, TypeError) as exc:
            report.errors.append((match_id, f"{type(exc).__name__}: {exc}"))
            continue
        if game.timestamp is None:
            report.without_date += 1
        else:
            report.timestamp_fields[game.timestamp_field] += 1
        sort_key = (game.timestamp is None, game.timestamp.timestamp() if game.timestamp else 0.0, match_id)
        built.append((sort_key, render(pgn_game)))

    if report.errors and not allow_errors:
        raise PgnBuildError(report.errors)

    built.sort(key=lambda item: item[0])
    atomic_write_text(out_path, "\n\n".join(text for _, text in built) + ("\n" if built else ""))
    report.written = len(built)
    return report
