"""Survey the raw data to check the schema assumptions before relying on them.

Reports which keys and value types Duolingo actually sends, the distinct
values of low-cardinality string fields (``outcome``, ``playerColor``,
``status``, ...), timestamp-like fields, and the evidence for the outcome
mapping. Two independent sources show what each ``outcome`` value means: a
game that ends in checkmate or stalemate has a certain result, and the match
list states every result from the player's side (``result`` + ``userColor``).
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from .games import MISSING, extract_timestamp, get_path, parse_timestamp
from .moves import MoveError, replay_uci, same_position
from .pgn import result_implied_by_board, result_implied_by_summary
from .settings import Mapping
from .store import RawStore

MAX_DISTINCT = 30
_SKIP_VALUES = ("detail.match.moveHistory[]",)

FINAL_STATES = ("checkmate, 1-0", "checkmate, 0-1", "stalemate", "not over on the board", "replay failed")


def _type_name(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, (int, float)):
        return "number"
    return {dict: "object", list: "array", str: "string"}.get(type(value), type(value).__name__)


@dataclass
class _PathStats:
    envelopes: int = 0
    types: Counter = field(default_factory=Counter)
    values: Counter = field(default_factory=Counter)
    too_many_values: bool = False
    ts_min: datetime | None = None
    ts_max: datetime | None = None
    ts_count: int = 0


def _walk(obj: Any, path: str, visit) -> None:
    visit(path, obj)
    if isinstance(obj, dict):
        for key, value in obj.items():
            _walk(value, f"{path}.{key}", visit)
    elif isinstance(obj, list):
        for item in obj:
            _walk(item, f"{path}[]", visit)


def _final_state(moves: Any) -> str:
    try:
        board = replay_uci(moves if isinstance(moves, list) else []).board
    except MoveError:
        return "replay failed"
    implied = result_implied_by_board(board)
    if implied is None:
        return "not over on the board"
    return "stalemate" if implied == "1/2-1/2" else f"checkmate, {implied}"


def survey(store: RawStore, mapping: Mapping) -> dict:
    stats: dict[str, _PathStats] = defaultdict(_PathStats)
    outcome_vs_final: dict[str, Counter] = defaultdict(Counter)
    outcome_vs_color: dict[str, Counter] = defaultdict(Counter)
    outcome_vs_summary: dict[str, Counter] = defaultdict(Counter)
    replay_errors: list[str] = []
    fen_checked = fen_mismatch = 0
    color_mismatch: list[str] = []
    with_timestamp = 0
    n = 0

    for path, envelope in store.iter_envelopes():
        n += 1
        seen_here: set[str] = set()

        def visit(p: str, value: Any) -> None:
            st = stats[p]
            if p not in seen_here:
                seen_here.add(p)
                st.envelopes += 1
            st.types[_type_name(value)] += 1
            if p in _SKIP_VALUES or isinstance(value, (dict, list)):
                return
            if isinstance(value, str) and not st.too_many_values:
                st.values[value] += 1
                if len(st.values) > MAX_DISTINCT:
                    st.too_many_values = True
                    st.values.clear()
            if isinstance(value, (int, float, str)) and not isinstance(value, bool):
                ts = parse_timestamp(value)
                if ts is not None:
                    st.ts_count += 1
                    st.ts_min = ts if st.ts_min is None else min(st.ts_min, ts)
                    st.ts_max = ts if st.ts_max is None else max(st.ts_max, ts)

        for section in ("summary", "detail"):
            _walk(envelope.get(section), section, visit)

        match = get_path(envelope, "detail.match")
        if not isinstance(match, dict):
            replay_errors.append(f"{path.name}: no detail.match object")
            continue
        outcome = match.get("outcome", MISSING)
        outcome_key = "<missing>" if outcome is MISSING else repr(outcome)
        final = _final_state(match.get("moveHistory"))
        if final == "replay failed":
            replay_errors.append(path.name)
        outcome_vs_final[outcome_key][final] += 1
        outcome_vs_color[outcome_key][repr(match.get("playerColor"))] += 1

        summary = envelope.get("summary") if isinstance(envelope.get("summary"), dict) else {}
        user_color = summary.get("userColor", MISSING)
        if user_color is not MISSING and user_color != match.get("playerColor"):
            color_mismatch.append(path.name)
        implied = result_implied_by_summary(summary.get("result", MISSING), user_color)
        outcome_vs_summary[outcome_key][implied or "not stated"] += 1
        if extract_timestamp(envelope, mapping.timestamp_fields)[0] is not None:
            with_timestamp += 1

        board_fen = match.get("boardFen")
        if isinstance(board_fen, str) and final != "replay failed":
            fen_checked += 1
            if not same_position(replay_uci(match["moveHistory"]).board, board_fen):
                fen_mismatch += 1

    # Evidence for each mapped outcome value.
    mapping_check = {}
    for outcome_key, finals in outcome_vs_final.items():
        value = outcome_key  # repr of the value
        mapped = next((r for k, r in mapping.outcome_map.items() if repr(k) == value), None)
        consistent = contradicting = 0
        for final, count in finals.items():
            if final.startswith("checkmate, ") or final == "stalemate":
                implied = "1/2-1/2" if final == "stalemate" else final.split(", ")[1]
                if mapped == implied:
                    consistent += count
                else:
                    contradicting += count
        stated = outcome_vs_summary[outcome_key]
        list_agrees = stated.get(mapped, 0) if mapped is not None else 0
        mapping_check[outcome_key] = {
            "mapped_to": mapped,
            "proven_consistent": consistent,
            "proven_contradicting": contradicting,
            "unprovable": sum(finals.values()) - consistent - contradicting,
            "list_agrees": list_agrees,
            "list_disagrees": sum(stated.values()) - list_agrees - stated.get("not stated", 0),
        }

    paths = {
        p: {
            "in_envelopes": st.envelopes,
            "types": dict(st.types),
            "string_values": None if st.too_many_values or not st.values else dict(st.values.most_common()),
            "timestamp_like": None
            if st.ts_count == 0
            else {"count": st.ts_count, "min": st.ts_min.isoformat(), "max": st.ts_max.isoformat()},
        }
        for p, st in sorted(stats.items())
    }
    return {
        "matches": n,
        "paths": paths,
        "outcome_vs_final_position": {k: dict(v) for k, v in outcome_vs_final.items()},
        "outcome_vs_player_color": {k: dict(v) for k, v in outcome_vs_color.items()},
        "outcome_vs_list_result": {k: dict(v) for k, v in outcome_vs_summary.items()},
        "user_color_mismatch": color_mismatch,
        "with_configured_timestamp": with_timestamp,
        "mapping_check": mapping_check,
        "mapping_verified_flag": mapping.outcome_verified,
        "replay_errors": replay_errors,
        "board_fen": {"checked": fen_checked, "mismatched": fen_mismatch},
        "configured_timestamp_fields": list(mapping.timestamp_fields),
    }


def format_report(report: dict) -> str:
    n = report["matches"]
    out = [f"Raw matches surveyed: {n}"]
    if n == 0:
        out.append("Nothing to survey yet: run `export` first.")
        return "\n".join(out)

    out.append("\n== Keys (present in how many matches; value types) ==")
    for p, info in report["paths"].items():
        if p in ("summary", "detail"):
            continue
        types = ", ".join(f"{t} ({c})" for t, c in info["types"].items())
        out.append(f"  {p}: {info['in_envelopes']}/{n}; {types}")

    out.append(f"\n== String fields with at most {MAX_DISTINCT} distinct values ==")
    for p, info in report["paths"].items():
        if info["string_values"]:
            vals = ", ".join(f"{v!r} ({c})" for v, c in info["string_values"].items())
            out.append(f"  {p}: {vals}")

    out.append("\n== Fields that look like timestamps ==")
    # moveTimestamps[0] is surveyed as moveTimestamps[].
    configured = {re.sub(r"\[-?\d+\]", "[]", c) for c in report["configured_timestamp_fields"]}
    any_ts = False
    for p, info in report["paths"].items():
        ts = info["timestamp_like"]
        if ts:
            any_ts = True
            mark = "configured" if p in configured else "NOT in timestamp_fields"
            out.append(f"  {p}: {ts['count']} values, {ts['min'][:10]} .. {ts['max'][:10]} ({mark})")
    if not any_ts:
        out.append("  none found; PGN dates will be ????.??.?? and the time trend falls back to list order")
    out.append(
        f"  configured timestamp_fields give a date for {report['with_configured_timestamp']}/{n} matches"
    )

    out.append("\n== outcome vs. final position (only mate/stalemate prove a result) ==")
    header = ["outcome"] + list(FINAL_STATES)
    rows = [header]
    for outcome_key, finals in sorted(report["outcome_vs_final_position"].items()):
        rows.append([outcome_key] + [str(finals.get(s, 0)) for s in FINAL_STATES])
    widths = [max(len(r[i]) for r in rows) for i in range(len(header))]
    for r in rows:
        out.append("  " + " | ".join(c.ljust(w) for c, w in zip(r, widths)))

    out.append("\n== outcome vs. playerColor ==")
    for outcome_key, colors in sorted(report["outcome_vs_player_color"].items()):
        out.append(f"  {outcome_key}: " + ", ".join(f"{c} ({k})" for c, k in colors.items()))

    out.append("\n== outcome vs. the result stated in the match list (result + userColor) ==")
    for outcome_key, stated in sorted(report["outcome_vs_list_result"].items()):
        out.append(f"  {outcome_key}: " + ", ".join(f"{r} ({c})" for r, c in sorted(stated.items())))
    if report["user_color_mismatch"]:
        out.append(
            f"  userColor differs from playerColor in {len(report['user_color_mismatch'])} match(es), "
            f"e.g. {report['user_color_mismatch'][:3]}"
        )

    out.append("\n== Mapping check (config/duolingo.json) ==")
    problems = 0
    for outcome_key, chk in sorted(report["mapping_check"].items()):
        if chk["mapped_to"] is None:
            problems += 1
            verdict = "NOT MAPPED: add it to config/duolingo.json"
        elif chk["proven_contradicting"] or chk["list_disagrees"]:
            problems += 1
            verdict = (
                f"CONTRADICTED by {chk['proven_contradicting']} final position(s) and "
                f"{chk['list_disagrees']} match-list result(s): the mapping is wrong"
            )
        elif chk["proven_consistent"] or chk["list_agrees"]:
            verdict = (
                f"consistent with {chk['proven_consistent']} mate/stalemate(s) "
                f"({chk['unprovable']} not decided on the board) and {chk['list_agrees']} match-list result(s)"
            )
        else:
            verdict = "no game proves it either way yet"
        out.append(f"  {outcome_key} -> {chk['mapped_to']}: {verdict}")

    if report["replay_errors"]:
        problems += 1
        out.append(f"\nReplay failures: {len(report['replay_errors'])} (e.g. {report['replay_errors'][:3]})")
    if report["user_color_mismatch"]:
        problems += 1
    fen = report["board_fen"]
    if fen["checked"]:
        out.append(f"\nboardFen agrees with the replayed position in {fen['checked'] - fen['mismatched']}/{fen['checked']} matches")
        if fen["mismatched"]:
            problems += 1

    out.append("")
    if problems:
        out.append("RESULT: the data does NOT fit the current assumptions; see above.")
    elif not report["mapping_verified_flag"]:
        out.append(
            "RESULT: no contradictions. If every outcome value above is proven consistent, "
            "set outcome_to_result.verified to true in config/duolingo.json."
        )
    else:
        out.append("RESULT: no contradictions; the mapping is marked verified.")
    return "\n".join(out)
