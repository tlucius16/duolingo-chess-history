"""Puzzles from your own games: data/analysis/*.csv -> data/puzzles/*.pgn.

Each puzzle is one position where you missed something, and asks for one move:

* ``mate-in-1``: you had a checkmate and played something else.
* ``avoid-stalemate``: you were winning and stalemated the opponent.
* ``missed-capture``: the best move took a piece and you did not capture at all.

A puzzle is only useful when good answers are not called wrong. Every mate is
accepted. Captures are searched again with Stockfish's two best moves, and kept
only if the best one is clearly better than the second. Stalemate positions
often have several winning moves; there are few, so they are kept and say so.

The files are made for lichess studies in "interactive lesson" mode: the main
line is the answer, and side lines (your move, other mates) carry the feedback
shown for that move. A study holds 64 chapters, hence the numbered files.
"""

from __future__ import annotations

import csv
import json
import math
import os
import re
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable, Iterable, Mapping, Sequence

import chess
import chess.engine
import chess.pgn

from .settings import ConfigError
from .store import atomic_write_json, atomic_write_text

MATE, STALEMATE, CAPTURE = "mate-in-1", "avoid-stalemate", "missed-capture"
THEMES = (MATE, STALEMATE, CAPTURE)
TITLES = {MATE: "Mate in 1", STALEMATE: "Avoid stalemate", CAPTURE: "Missed capture"}

CHAPTERS_PER_FILE = 64        # lichess's limit per study
WINNING_CP = 300              # "you were winning" before a stalemate
MIN_CAPTURE_LOSS_CP = 200     # what not capturing must have cost
MIN_PIECE_VALUE = 3
MIN_GAP = 0.2                 # winning chances between best and second move: a "mistake" in metrics.jl
CHECK_NODES = 200_000         # for two lines, so about the analysis default (100k) for each
ALL_MOVES_NODES = 1_000_000   # for every legal move at once
MAX_LINES = 256               # Stockfish's MultiPV limit, more than any position has moves
STILL_WINNING = 0.1           # winning chances another answer may give up: less than an "inaccuracy"
MATE_SCORE = 100_000
PIECE_VALUE = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 0}

MOVE_COLUMNS = ("match_id", "ply", "move_number", "is_player", "uci", "eval_before_cp", "mate_before", "cpl",
                "best_move", "epd_before")
GAME_COLUMNS = ("match_id", "date", "opponent_type", "bot_family", "bot_level")


@dataclass(frozen=True)
class Check:
    """Stockfish's two best moves; scores are centipawns for the side to move."""

    best: str
    best_cp: int
    second_cp: int | None     # None: there is only one legal move

    @property
    def gap(self) -> float:
        if self.second_cp is None:
            return math.inf
        return winning_chances(self.best_cp) - winning_chances(self.second_cp)


@dataclass(frozen=True)
class Puzzle:
    theme: str
    match_id: str
    date: str                 # ISO date, "" when unknown
    opponent: str
    ply: int
    move_number: int
    epd: str
    played: str
    solution: str
    also_mate: tuple[str, ...] = ()
    check: Check | None = None
    also_winning: tuple[str, ...] = ()      # stalemate puzzles: other moves that keep the win

    def board(self) -> chess.Board:
        return chess.Board(f"{self.epd} 0 {self.move_number}")


@dataclass
class PuzzleReport:
    counts: Counter = field(default_factory=Counter)
    files: list[Path] = field(default_factory=list)
    puzzles: dict[str, list[Puzzle]] = field(default_factory=dict)      # by theme
    captures_found: int = 0
    captures_clear: int = 0


def winning_chances(cp: float) -> float:
    """Same formula and cap as analysis/src/metrics.jl."""
    return 2 / (1 + math.exp(-0.00368208 * max(-1000, min(1000, cp)))) - 1


# --------------------------------------------------------------------------
# Finding candidates
# --------------------------------------------------------------------------


def read_table(path: Path, columns: Sequence[str]) -> list[dict[str, str]]:
    if not path.is_file():
        raise ConfigError(f"{path} not found: run the analysis first (analysis/scripts/analyze.jl).")
    with path.open(encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        missing = [c for c in columns if c not in (reader.fieldnames or [])]
        if missing:
            raise ConfigError(f"{path} has no column(s) {', '.join(missing)}: rerun the analysis.")
        return list(reader)


def opponent_label(game: Mapping[str, str]) -> str:
    """Bots by family and level. People are never named: these files are meant to be uploaded."""
    if game["opponent_type"] != "bot":
        return "Opponent"
    return " ".join(part for part in (game["bot_family"], game["bot_level"]) if part) or "Duolingo bot"


def mating_moves(board: chess.Board) -> list[str]:
    mates = []
    for move in board.legal_moves:
        board.push(move)
        if board.is_checkmate():
            mates.append(move.uci())
        board.pop()
    return mates


def captured_value(board: chess.Board, move: chess.Move) -> int:
    victim = board.piece_at(move.to_square) if board.is_capture(move) else None
    return PIECE_VALUE[victim.piece_type] if victim else 0


def find_candidates(moves: Iterable[Mapping[str, str]], games: Iterable[Mapping[str, str]]) -> list[Puzzle]:
    """Every position that fits a theme. Captures still need `check_captures`."""
    by_id = {g["match_id"]: g for g in games}
    found = []
    for row in moves:
        if row["is_player"] != "true":
            continue
        board = chess.Board(f"{row['epd_before']} 0 1")
        played = chess.Move.from_uci(row["uci"])
        after = board.copy(stack=False)
        after.push(played)
        if after.is_checkmate():
            continue

        pov = 1 if board.turn == chess.WHITE else -1      # the table's evals are White's
        mates = mating_moves(board) if row["mate_before"] and int(row["mate_before"]) * pov == 1 else []
        best = row["best_move"]
        also_mate: tuple[str, ...] = ()
        if after.is_stalemate() and float(row["eval_before_cp"]) * pov >= WINNING_CP and best:
            theme = STALEMATE
        elif mates:
            theme = MATE
        elif (
            best and best != row["uci"] and not row["mate_before"]
            and float(row["cpl"]) >= MIN_CAPTURE_LOSS_CP
            and not board.is_capture(played)
            and captured_value(board, chess.Move.from_uci(best)) >= MIN_PIECE_VALUE
        ):
            theme = CAPTURE
        else:
            continue
        if mates:
            best = best if best in mates else mates[0]
            also_mate = tuple(m for m in mates if m != best)

        game = by_id[row["match_id"]]
        found.append(Puzzle(
            theme=theme, match_id=row["match_id"], date=game["date"], opponent=opponent_label(game),
            ply=int(row["ply"]), move_number=int(row["move_number"]), epd=row["epd_before"],
            played=row["uci"], solution=best, also_mate=also_mate,
        ))
    return found


# --------------------------------------------------------------------------
# Checking captures with Stockfish
# --------------------------------------------------------------------------


def engine_env(environ: Mapping[str, str]) -> dict[str, str]:
    """The Duolingo credentials loaded from .env are none of the engine's business."""
    return {k: v for k, v in environ.items() if not k.upper().startswith("DUOLINGO_")}


Lines = list[tuple[str, int]]      # (move, centipawns for the side to move), best first


def _search(command: str | list[str], epds: list[str], nodes: int, lines: int) -> tuple[str, dict[str, Lines]]:
    found = {}
    with chess.engine.SimpleEngine.popen_uci(command, env=engine_env(os.environ)) as engine:
        engine.configure({"Threads": 1, "Hash": 16})
        for epd in epds:
            board = chess.Board(f"{epd} 0 1")
            # A new `game` clears the hash, so results do not depend on the order of the positions.
            infos = engine.analyse(board, chess.engine.Limit(nodes=nodes), multipv=lines, game=object())
            found[epd] = [(i["pv"][0].uci(), i["score"].pov(board.turn).score(mate_score=MATE_SCORE)) for i in infos]
        return engine.id.get("name", "unknown engine"), found


def search_positions(
    command: str | list[str], epds: Iterable[str], cache_path: Path, *, nodes: int, lines: int, workers: int = 4,
    log: Callable[[str], None] = print,
) -> dict[str, Lines]:
    """The best `lines` moves of each position, cached per engine version and search settings."""
    try:
        engine_name, _ = _search(command, [], nodes, lines)
    except (OSError, chess.engine.EngineError) as exc:
        raise ConfigError(
            f"Could not start Stockfish ({command}): {exc}. Set STOCKFISH_PATH, or use --no-engine to skip captures."
        ) from exc
    key = f"{engine_name} | nodes={nodes} | lines={lines}"
    cache = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.is_file() else {}
    known = {epd: [(move, cp) for move, cp in found] for epd, found in cache.get(key, {}).items()}

    epds = sorted(set(epds))
    todo = [epd for epd in epds if epd not in known]
    if todo:
        workers = max(1, min(workers, (os.cpu_count() or 2) - 1, len(todo)))
        log(f"Checking {len(todo)} puzzle position(s) with {engine_name}...")
        with ThreadPoolExecutor(workers) as pool:
            for _, found in pool.map(lambda i: _search(command, todo[i::workers], nodes, lines), range(workers)):
                known.update(found)
        cache[key] = dict(sorted(known.items()))
        atomic_write_json(cache_path, cache)
    return {epd: known[epd] for epd in epds}


def check_positions(command: str | list[str], epds: Iterable[str], cache_path: Path, **options) -> dict[str, Check]:
    found = search_positions(command, epds, cache_path, nodes=CHECK_NODES, lines=2, **options)
    return {epd: Check(*lines[0], lines[1][1] if len(lines) > 1 else None) for epd, lines in found.items()}


def add_winning_moves(
    puzzles: list[Puzzle], command: str | list[str], cache_path: Path, **options,
) -> list[Puzzle]:
    """Fill `also_winning`: a won position usually has more than one good move."""
    found = search_positions(command, (p.epd for p in puzzles), cache_path,
                             nodes=ALL_MOVES_NODES, lines=MAX_LINES, **options)
    result = []
    for p in puzzles:
        best = winning_chances(found[p.epd][0][1])
        good = tuple(m for m, cp in found[p.epd]
                     if m not in (p.solution, p.played) and best - winning_chances(cp) < STILL_WINNING)
        result.append(replace(p, also_winning=good))
    return result


def keep_clear_captures(candidates: Iterable[Puzzle], checks: Mapping[str, Check]) -> list[Puzzle]:
    """Captures that both searches prefer, by a clear margin over any other move."""
    kept = []
    for p in candidates:
        check = checks[p.epd]
        if check.best == p.solution and check.gap >= MIN_GAP:
            kept.append(replace(p, check=check))
    return kept


# --------------------------------------------------------------------------
# Choosing and writing
# --------------------------------------------------------------------------


def select(puzzles: Iterable[Puzzle], per_game: int) -> list[Puzzle]:
    """Newest first, at most `per_game` per game and theme, and never the same position twice.

    Missed mates come in runs of near-identical positions, so a game contributes
    its best ones: mates with the fewest solutions, captures with the widest margin.
    """
    def quality(p: Puzzle) -> tuple:
        return (len(p.also_mate), -(p.check.gap if p.check else 0), p.ply)

    by_game: dict[tuple[str, str], list[Puzzle]] = defaultdict(list)
    for p in puzzles:
        by_game[p.theme, p.match_id].append(p)
    newest_first = sorted(by_game.values(), key=lambda ps: (ps[0].date, ps[0].match_id), reverse=True)

    chosen, seen = [], set()
    for group in newest_first:
        fresh = [p for p in sorted(group, key=quality) if p.epd not in seen][:per_game]
        seen.update(p.epd for p in fresh)
        chosen.extend(sorted(fresh, key=lambda p: p.ply))
    return chosen


def format_eval(cp: int) -> str:
    if abs(cp) > MATE_SCORE - 1000:
        n = MATE_SCORE - abs(cp)
        return f"mate in {n}" if cp > 0 else f"getting mated in {n}"
    return f"{cp / 100:+.1f}"


def puzzle_texts(p: Puzzle) -> tuple[str, str, str]:
    """(question, comment on the solution, comment on the move played in the game)."""
    board = p.board()
    played_san = board.san(chess.Move.from_uci(p.played))
    solution = chess.Move.from_uci(p.solution)
    if p.theme == MATE:
        return ("Find the checkmate in one move.",
                f"Checkmate! In the game you played {played_san}.",
                "You played this in the game, but it is not checkmate.")
    if p.theme == STALEMATE:
        verdict = "Checkmate!" if _is_mate(board, solution) else "This keeps the win."
        return ("You are winning. Find the best move, and do not leave the opponent without a legal move.",
                f"{verdict} In the game you played {played_san}, which was stalemate.",
                "You played this in the game. It is stalemate, so only a draw.")
    victim = chess.piece_name(board.piece_at(solution.to_square).piece_type)
    rest = f"; the next best move is {format_eval(p.check.second_cp)}" if p.check.second_cp is not None else ""
    return ("Find the best capture.",
            f"This takes the {victim} ({format_eval(p.check.best_cp)}{rest}). In the game you played {played_san}.",
            "You played this in the game, but there was a piece to take.")


def puzzle_to_pgn(p: Puzzle) -> str:
    board = p.board()
    side = "White" if board.turn == chess.WHITE else "Black"
    solution = chess.Move.from_uci(p.solution)
    question, answer, feedback = puzzle_texts(p)
    if p.theme == STALEMATE and not _is_mate(board, solution):
        question += " (Other moves may win too, but only Stockfish's choice is accepted.)"

    game = chess.pgn.Game()
    game.setup(board)
    headers = game.headers
    headers["Event"] = TITLES[p.theme]
    headers["Site"] = "Duolingo Chess"
    headers["Date"] = p.date.replace("-", ".") or "????.??.??"
    headers["Round"] = "-"
    headers["White"], headers["Black"] = ("You", p.opponent) if side == "White" else (p.opponent, "You")
    headers["Orientation"] = side.lower()
    headers["ChapterName"] = f"{TITLES[p.theme]}: {p.date or 'undated'}, move {p.move_number}"

    nag = chess.pgn.NAG_BLUNDER if p.theme == STALEMATE else chess.pgn.NAG_MISTAKE
    game.comments = [f"{side} to play. {question}"]
    game.add_main_variation(solution, comment=answer)
    game.add_variation(chess.Move.from_uci(p.played), comment=feedback, nags=[nag])
    for uci in p.also_mate:
        game.add_variation(chess.Move.from_uci(uci), comment="Correct: this is checkmate too.")
    return game.accept(chess.pgn.StringExporter(headers=True, variations=True, comments=True))


def _is_mate(board: chess.Board, move: chess.Move) -> bool:
    after = board.copy(stack=False)
    after.push(move)
    return after.is_checkmate()


def write_theme(out_dir: Path, theme: str, puzzles: list[Puzzle]) -> list[Path]:
    """Write <theme>-01.pgn, -02.pgn, ... and drop numbered files left over from a longer run."""
    written = []
    for start in range(0, len(puzzles), CHAPTERS_PER_FILE):
        path = out_dir / f"{theme}-{len(written) + 1:02d}.pgn"
        texts = [puzzle_to_pgn(p) for p in puzzles[start:start + CHAPTERS_PER_FILE]]
        atomic_write_text(path, "\n\n".join(texts) + "\n")
        written.append(path)
    for old in out_dir.glob(f"{theme}-*.pgn"):
        if old not in written and re.fullmatch(rf"{re.escape(theme)}-\d\d\.pgn", old.name):
            old.unlink()
    return written


def collect_puzzles(
    data_dir: Path, *, engine: str | list[str] | None, per_game: int = 1, log: Callable[[str], None] = print,
) -> PuzzleReport:
    """Find, check and choose the puzzles. With ``engine=None`` there are no captures."""
    data_dir = Path(data_dir)
    cache_path = data_dir / "cache" / "puzzle_checks.json"
    candidates = find_candidates(
        read_table(data_dir / "analysis" / "moves.csv", MOVE_COLUMNS),
        read_table(data_dir / "analysis" / "games.csv", GAME_COLUMNS),
    )
    report = PuzzleReport()
    by_theme = {theme: [p for p in candidates if p.theme == theme] for theme in THEMES}
    report.captures_found = len(by_theme[CAPTURE])
    if engine is None:
        del by_theme[CAPTURE]
    else:
        if by_theme[CAPTURE]:
            checks = check_positions(engine, (p.epd for p in by_theme[CAPTURE]), cache_path, log=log)
            by_theme[CAPTURE] = keep_clear_captures(by_theme[CAPTURE], checks)
            report.captures_clear = len(by_theme[CAPTURE])
        if by_theme[STALEMATE]:
            by_theme[STALEMATE] = add_winning_moves(by_theme[STALEMATE], engine, cache_path, log=log)

    for theme, puzzles in by_theme.items():
        report.puzzles[theme] = select(puzzles, per_game)
        report.counts[theme] = len(report.puzzles[theme])
    return report


def write_puzzles(data_dir: Path, report: PuzzleReport) -> None:
    """Write data/puzzles/. Files of themes that were not collected are left alone."""
    for theme, puzzles in report.puzzles.items():
        report.files += write_theme(Path(data_dir) / "puzzles", theme, puzzles)


def export_puzzles(data_dir: Path, **options) -> PuzzleReport:
    report = collect_puzzles(data_dir, **options)
    write_puzzles(data_dir, report)
    return report
