"""data/chess.html: one self-contained page to practise and review your games.

The page is assembled from web/ and the analysis tables. It needs no server and
loads nothing from the network, so it opens straight from disk.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from pathlib import Path

import chess
import chess.svg

from .puzzles import MATE_SCORE, TITLES, Puzzle, PuzzleReport, lines_after, opponent_label, puzzle_texts, read_table
from .settings import REPO_ROOT, load_move_labels
from .store import atomic_write_text

WEB_DIR = REPO_ROOT / "web"
SCRIPTS = (REPO_ROOT / "chess" / "chess.js",
           *(WEB_DIR / f"{name}.js" for name in ("board", "bars", "line", "explain", "engine", "train", "review", "play", "app")))

GAME_LINE_NODES = 100_000       # as many as in the analysis
# After any other move that was not Stockfish's first choice, the page shows that choice and what follows it.
NOTHING_TO_IMPROVE = ("brilliant", "great", "best", "book", "forced")
WINNING_CP = 500        # from here on, a position counts as won

SIDES, PHASES = ("player", "opponent"), ("opening", "middlegame", "endgame")
MOVE_COLUMNS = ("match_id", "ply", "uci", "san", "eval_before_cp", "eval_after_cp", "mate_before", "label", "best_move",
                "epd_before")
GAME_COLUMNS = ("match_id", "sequence", "date", "player_color", "player_result", "final_position", "end_condition",
                "opening", "player_acpl", "player_accuracy", "opponent_accuracy",
                *(f"{side}_accuracy_{phase}" for side in SIDES for phase in PHASES),
                "opponent_type", "bot_family", "bot_level")


def puzzle_id(p: Puzzle) -> str:
    """Stable across rebuilds: the trainer's progress is stored under it."""
    return hashlib.sha256(f"{p.theme}|{p.epd}".encode()).hexdigest()[:12]


def _value(p: Puzzle) -> dict | None:
    """What the check found the position after the solution to be worth, for the side that played it."""
    return None if p.check is None else _score(p.check.best_cp)


def _score(cp: int) -> dict:
    """A score with mates apart, for the side that has just moved."""
    moves = MATE_SCORE - abs(cp)
    if moves >= 1000:
        return {"cp": cp, "mate": None}
    return {"cp": 1000, "mate": moves - 1} if cp > 0 else {"cp": -1000, "mate": -moves}


def puzzle_data(p: Puzzle) -> dict:
    question, answer, feedback = puzzle_texts(p)
    return {
        "id": puzzle_id(p), "theme": p.theme, "fen": p.board().fen(),
        "played": p.played, "solution": p.solution,
        "accepted": list(dict.fromkeys((p.solution, *p.also_mate, *p.also_good))), "replies": dict(p.replies),
        "value": _value(p),
        "lines": {uci: {**_score(line.cp), "moves": " ".join(line.moves)} for uci, line in p.lines.items()},
        "question": question, "answer": answer, "feedback": feedback,
        "date": p.date, "move": p.move_number, "opponent": p.opponent, "ply": p.ply,
    }


def _number(cell: str) -> float | None:
    return float(cell) if cell else None


def game_data(game: dict[str, str], moves: list[dict[str, str]], label_index: dict[str, int]) -> dict:
    """One game, as compact lists. evals[k] and mate[k] belong to the position after k moves, White's view."""
    moves = sorted(moves, key=lambda m: int(m["ply"]))
    if [int(m["ply"]) for m in moves] != list(range(1, len(moves) + 1)):
        raise ValueError(f"moves.csv has gaps in match {game['match_id']}: rerun the analysis.")
    evals = [round(float(m["eval_before_cp"])) for m in moves]
    evals.append(round(float(moves[-1]["eval_after_cp"])) if moves else 0)
    return {
        "date": game["date"], "color": game["player_color"][0], "result": game["player_result"],
        "opponent": opponent_label(game), "opening": game["opening"],
        "end": game["end_condition"].replace("_", " "), "over": game["final_position"],
        "acpl": round(float(game["player_acpl"])) if game["player_acpl"] else None,
        # yours, then the opponent's; the whole game and each phase
        "accuracy": [_number(game[f"{side}_accuracy"]) for side in SIDES],
        "phases": [[_number(game[f"{side}_accuracy_{phase}"]) for side in SIDES] for phase in PHASES],
        "uci": [m["uci"] for m in moves], "san": [m["san"] for m in moves], "evals": evals,
        "mate": {k: int(m["mate_before"]) for k, m in enumerate(moves) if m["mate_before"]},
        "best": [m["best_move"] or None for m in moves],
        "labels": [label_index[m["label"]] for m in moves],
        "lines": {},            # by ply: what follows Stockfish's choice there, see add_game_lines
    }


def load_games(data_dir: Path) -> tuple[list[dict], dict[str, int], list[list[str]]]:
    """All games, newest first, where each match id ended up, and each game's positions before every move."""
    tables = Path(data_dir) / "analysis"
    label_index = {label["id"]: i for i, label in enumerate(load_move_labels()["labels"])}
    moves = defaultdict(list)
    for row in read_table(tables / "moves.csv", MOVE_COLUMNS):
        moves[row["match_id"]].append(row)
    rows = sorted(read_table(tables / "games.csv", GAME_COLUMNS), key=lambda g: int(g["sequence"]), reverse=True)
    games = [game_data(g, moves[g["match_id"]], label_index) for g in rows]
    positions = [[m["epd_before"] for m in sorted(moves[g["match_id"]], key=lambda m: int(m["ply"]))] for g in rows]
    return games, {g["match_id"]: i for i, g in enumerate(rows)}, positions


def unfinished_wins(games: list[dict]) -> list[dict]:
    """The games you were winning but did not win, each with your last move from a winning position."""
    found = []
    for index, game in enumerate(games):
        if game["result"] == "win":
            continue
        sign, first = (1, 0) if game["color"] == "w" else (-1, 1)
        winning = [k for k in range(first, len(game["uci"]), 2)
                   if game["evals"][k] * sign >= WINNING_CP or game["mate"].get(k, 0) * sign > 0]
        if winning:
            board = chess.Board()
            for uci in game["uci"][:winning[-1]]:
                board.push_uci(uci)
            found.append({"game": index, "ply": winning[-1], "fen": board.fen()})
    return found


def add_game_lines(games: list[dict], positions: list[list[str]], engine: str | list[str], cache_path: Path) -> None:
    """What would have followed Stockfish's choice, for each of your moves that the page explains it for."""
    labels, wanted = load_move_labels()["labels"], []
    for game, before in zip(games, positions):
        for ply, (epd, uci, best, label) in enumerate(zip(before, game["uci"], game["best"], game["labels"]), start=1):
            mine = (ply % 2 == 1) == (game["color"] == "w")
            if mine and best and best != uci and labels[label]["id"] not in NOTHING_TO_IMPROVE:
                wanted.append((game, ply, epd, best))
    lines = lines_after(engine, ((epd, best, True) for _, _, epd, best in wanted), cache_path, nodes=GAME_LINE_NODES)
    for game, ply, epd, best in wanted:
        if (epd, best) in lines:
            game["lines"][ply] = " ".join(lines[epd, best].moves)


def page_data(data_dir: Path, report: PuzzleReport, engine: str | list[str] | None = None) -> dict:
    games, index, positions = load_games(data_dir)
    if engine is not None:
        add_game_lines(games, positions, engine, Path(data_dir) / "cache" / "puzzle_checks.json")
    puzzles = [p for group in report.puzzles.values() for p in group]
    puzzles.sort(key=lambda p: (p.date, p.match_id, p.ply), reverse=True)
    return {
        "themes": {theme: TITLES[theme] for theme in report.puzzles},
        "labels": load_move_labels()["labels"],
        "nothingToImprove": NOTHING_TO_IMPROVE,
        "puzzles": [{**puzzle_data(p), "game": index[p.match_id]} for p in puzzles],
        "games": games,
        "unfinished": unfinished_wins(games),
    }


def render_page(data: dict) -> str:
    # "<" only occurs inside JSON strings, so escaping it there keeps the data from closing the script tag.
    parts = {
        "STYLE": (WEB_DIR / "style.css").read_text(encoding="utf-8"),
        "PIECES": "".join(chess.svg.PIECES.values()),
        "DATA": json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c"),
        "SCRIPTS": "\n".join(f"<script>\n{path.read_text(encoding='utf-8')}</script>" for path in SCRIPTS),
    }
    template = (WEB_DIR / "page.html").read_text(encoding="utf-8")
    return re.sub(r"\{\{([A-Z]+)\}\}", lambda m: parts[m[1]], template)


def write_page(data_dir: Path, report: PuzzleReport, engine: str | list[str] | None = None) -> Path:
    path = Path(data_dir) / "chess.html"
    atomic_write_text(path, render_page(page_data(data_dir, report, engine)))
    return path
