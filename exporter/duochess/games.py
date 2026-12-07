"""Turn a raw envelope (data/raw/{matchId}.json) into a typed Game."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from .settings import Mapping

MISSING = object()
_MIN_YEAR, _MAX_YEAR = 2015, 2100
_NUMBER_RE = re.compile(r"^\d+(\.\d+)?$")


def get_path(obj: Any, dotted: str) -> Any:
    """``get_path(env, "detail.match.outcome")``; returns MISSING when absent."""
    node = obj
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            return MISSING
        node = node[part]
    return node


def parse_timestamp(value: Any) -> datetime | None:
    """Parse epoch seconds/ms/us (number or numeric string) or ISO-8601 into UTC.

    Values that do not land between 2015 and 2100 are rejected, which is what
    tells seconds, milliseconds and microseconds apart.
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str):
        text = value.strip()
        if _NUMBER_RE.match(text):
            value = float(text)
        else:
            try:
                dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
            except ValueError:
                return None
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            dt = dt.astimezone(timezone.utc)
            return dt if _MIN_YEAR <= dt.year <= _MAX_YEAR else None
    if isinstance(value, (int, float)):
        for divisor in (1, 1_000, 1_000_000):
            try:
                dt = datetime.fromtimestamp(value / divisor, tz=timezone.utc)
            except (OverflowError, OSError, ValueError):
                continue
            if _MIN_YEAR <= dt.year <= _MAX_YEAR:
                return dt
    return None


def extract_timestamp(envelope: dict, fields: tuple[str, ...]) -> tuple[datetime | None, str | None]:
    """First configured field that is present and parses as a timestamp."""
    for dotted in fields:
        value = get_path(envelope, dotted)
        if value is MISSING:
            continue
        parsed = parse_timestamp(value)
        if parsed is not None:
            return parsed, dotted
    return None, None


def _nonempty_str(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


@dataclass(frozen=True)
class Game:
    match_id: str
    player_color: str
    moves: tuple[str, ...]
    outcome: Any
    opponent_name: str | None
    timestamp: datetime | None
    timestamp_field: str | None
    end_condition: str | None


def game_from_envelope(envelope: dict, mapping: Mapping) -> Game:
    match = envelope["detail"]["match"]
    summary = envelope.get("summary") if isinstance(envelope.get("summary"), dict) else {}
    timestamp, ts_field = extract_timestamp(envelope, mapping.timestamp_fields)
    return Game(
        match_id=str(envelope["matchId"]),
        player_color=match["playerColor"],
        moves=tuple(match["moveHistory"]),
        outcome=match.get("outcome", MISSING),
        opponent_name=_nonempty_str(summary.get("opponentName"))
        or _nonempty_str(match.get("opponentName")),
        timestamp=timestamp,
        timestamp_field=ts_field,
        end_condition=_nonempty_str(match.get("endCondition")),
    )
