"""Checks that Duolingo's JSON still looks the way this pipeline assumes.

Assumptions (taken from the upstream extension's content.js/background.js):

* match list:   ``{"matchHistory": [{"matchId": ..., "opponentName": ...}, ...]}``
* match detail: ``{"match": {"moveHistory": ["e2e4", ...], "playerColor": "white"|"black",
  "outcome": ...}}``; moves are legal UCI from the standard starting position.

Anything else is reported as a problem. The exporter stops on the first
match whose detail does not fit, instead of guessing.
"""

from __future__ import annotations

from typing import Any

from .moves import MoveError, replay_uci, same_position
from .settings import Mapping


class SchemaError(Exception):
    def __init__(self, what: str, problems: list[str]) -> None:
        self.what = what
        self.problems = problems
        listing = "\n".join(f"  - {p}" for p in problems)
        super().__init__(f"{what} does not match the expected schema:\n{listing}")


def describe(value: Any) -> str:
    """Type (and keys, for objects) of *value*, without printing the data itself."""
    if isinstance(value, dict):
        return f"object with keys {sorted(value)}"
    if isinstance(value, list):
        return f"array of length {len(value)}"
    return type(value).__name__


def _is_id(value: Any) -> bool:
    return (isinstance(value, str) and value != "") or (
        isinstance(value, int) and not isinstance(value, bool)
    )


def validate_match_list(payload: Any) -> list[dict]:
    """Return ``payload["matchHistory"]`` or raise SchemaError."""
    if not isinstance(payload, dict):
        raise SchemaError("Match list", [f"expected a JSON object, got {describe(payload)}"])
    if "matchHistory" not in payload:
        raise SchemaError("Match list", [f"no 'matchHistory' key; got {describe(payload)}"])
    history = payload["matchHistory"]
    if not isinstance(history, list):
        raise SchemaError("Match list", [f"'matchHistory' is {describe(history)}, expected an array"])

    problems = []
    for i, entry in enumerate(history):
        if not isinstance(entry, dict):
            problems.append(f"matchHistory[{i}] is {describe(entry)}, expected an object")
        elif not _is_id(entry.get("matchId")):
            problems.append(f"matchHistory[{i}] has no usable 'matchId'; it is {describe(entry)}")
        if len(problems) >= 10:
            problems.append("(stopped after 10 problems)")
            break
    if problems:
        raise SchemaError("Match list", problems)
    return history


def match_id_of(entry: dict) -> str:
    return str(entry["matchId"])


def is_in_progress(detail: Any, mapping: Mapping) -> bool:
    match = detail.get("match") if isinstance(detail, dict) else None
    return isinstance(match, dict) and match.get("status") in mapping.in_progress_statuses


def validate_match_detail(payload: Any, match_id: str, mapping: Mapping) -> list[str]:
    """Problems with one match detail; an empty list means it fits the assumptions.

    In-progress matches (``status`` listed in ``in_progress_statuses``) are only
    checked for shape, since they have no outcome yet.
    """
    if not isinstance(payload, dict):
        return [f"expected a JSON object, got {describe(payload)}"]
    match = payload.get("match")
    if not isinstance(match, dict):
        return [f"no 'match' object; got {describe(payload)}"]

    problems: list[str] = []

    # The detail must describe the match that was asked for. (The extension's
    # row-index matching can attach the wrong game to a row; never repeat that.)
    for key in ("matchId", "id"):
        if key in match and str(match[key]) != match_id:
            problems.append(f"match.{key} is {match[key]!r}, but match {match_id!r} was requested")

    color = match.get("playerColor")
    if color not in mapping.player_colors:
        problems.append(
            f"match.playerColor is {color!r}, expected one of {list(mapping.player_colors)}"
        )

    history = match.get("moveHistory")
    if not isinstance(history, list):
        problems.append(f"match.moveHistory is {describe(history)}, expected an array of UCI strings")
    else:
        try:
            replay = replay_uci(history)
        except MoveError as exc:
            problems.append(f"match.moveHistory does not replay from the standard start: {exc}")
        else:
            board_fen = match.get("boardFen")
            if isinstance(board_fen, str) and not same_position(replay.board, board_fen):
                problems.append(
                    "match.boardFen does not equal the position after replaying moveHistory "
                    f"(boardFen {board_fen!r}, replayed {replay.board.fen()!r})"
                )

    if is_in_progress(payload, mapping):
        return problems

    if "outcome" not in match:
        problems.append(f"finished match has no 'outcome' key; match is {describe(match)}")
    return problems
