"""data/chess.html: one self-contained page to practise and review your games.

The page is assembled from web/ and the analysis tables. It needs no server and
loads nothing from the network, so it opens straight from disk.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import chess
import chess.svg

from .puzzles import TITLES, Puzzle, PuzzleReport, puzzle_texts
from .settings import REPO_ROOT
from .store import atomic_write_text

WEB_DIR = REPO_ROOT / "web"
SCRIPTS = (REPO_ROOT / "chess" / "chess.js", WEB_DIR / "board.js", WEB_DIR / "train.js", WEB_DIR / "app.js")


def puzzle_id(p: Puzzle) -> str:
    """Stable across rebuilds: the trainer's progress is stored under it."""
    return hashlib.sha256(f"{p.theme}|{p.epd}".encode()).hexdigest()[:12]


def puzzle_data(p: Puzzle) -> dict:
    question, answer, feedback = puzzle_texts(p)
    return {
        "id": puzzle_id(p), "theme": p.theme, "fen": p.board().fen(),
        "played": p.played, "solution": p.solution,
        "accepted": list(dict.fromkeys((p.solution, *p.also_mate, *p.also_winning))),
        "question": question, "answer": answer, "feedback": feedback,
        "date": p.date, "move": p.move_number, "opponent": p.opponent,
    }


def page_data(report: PuzzleReport) -> dict:
    puzzles = [p for group in report.puzzles.values() for p in group]
    puzzles.sort(key=lambda p: (p.date, p.match_id, p.ply), reverse=True)
    return {
        "themes": {theme: TITLES[theme] for theme in report.puzzles},
        "puzzles": [puzzle_data(p) for p in puzzles],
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


def write_page(data_dir: Path, report: PuzzleReport) -> Path:
    path = Path(data_dir) / "chess.html"
    atomic_write_text(path, render_page(page_data(report)))
    return path
