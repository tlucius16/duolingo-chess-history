"""Puzzles from your own games: data/analysis/*.csv -> data/puzzles/*.pgn.

Each puzzle is one position where you missed something:

* ``mate-in-1``: you had a checkmate and played something else.
* ``mate-in-2``: you could force checkmate in two moves and let it go.
* ``avoid-stalemate``: you were winning and stalemated the opponent.
* ``missed-capture``: the best move took a piece and you did not capture at all.
* ``avoid-blunder``: your move lost a piece or allowed a forced mate; find a safe one.

A puzzle is only useful when good answers are not called wrong. Every mate is
accepted, and mates in two are proved by trying every defence. For blunders,
every move that is not itself a mistake is accepted. Captures are searched again
with Stockfish's two best moves, and kept only if the best one is clearly better
than the second. Stalemate positions often have several winning moves; there are
few, so they are kept and say so.

The practice page (page.py) has all themes. Lichess accepts a single answer, so
only the themes that suit it are written as PGN. Those files are made for
lichess studies in "interactive lesson" mode: the main line is the answer, and
side lines (your move, other mates) carry the feedback shown for that move. A
study holds 64 chapters, hence the numbered files.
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

MATE, MATE_IN_2, STALEMATE = "mate-in-1", "mate-in-2", "avoid-stalemate"
CAPTURE, BLUNDER = "missed-capture", "avoid-blunder"
TITLES = {MATE: "Mate in 1", MATE_IN_2: "Mate in 2", STALEMATE: "Avoid stalemate", CAPTURE: "Missed capture",
          BLUNDER: "Avoid the blunder"}
THEMES = tuple(TITLES)
LICHESS_THEMES = (MATE, STALEMATE, CAPTURE)
ENGINE_THEMES = (CAPTURE, BLUNDER)

CHAPTERS_PER_FILE = 64        # lichess's limit per study
WINNING_CP = 300              # "you were winning" before a stalemate
MIN_CAPTURE_LOSS_CP = 200     # what not capturing must have cost
MIN_PIECE_VALUE = 3
MIN_GAP = 0.2                 # winning chances between best and second move: a "mistake" in metrics.jl
CHECK_NODES = 200_000         # for two lines, so about the analysis default (100k) for each
ALL_MOVES_NODES = 1_000_000   # for every legal move at once
MAX_LINES = 256               # Stockfish's MultiPV limit, more than any position has moves
STILL_WINNING = 0.1           # winning chances another answer may give up: less than an "inaccuracy"
LINE_NODES = 200_000          # for the moves that follow an answer
LINE_PLIES = (4, 12)          # how many of them to show, at least and at most
NOT_LOST_CP = -200            # a blunder puzzle starts from a position worth saving
MIN_BLUNDER_LOSS = 0.15       # expected points: a serious mistake is worth a puzzle too
BLUNDERS_CHECKED = 2          # per game, the costliest ones: each takes about a second to search
MAX_SAFE_SHARE = 0.5          # with more safe moves than this, any move would do
MATE_SCORE = 100_000
PIECE_VALUE = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 0}

MOVE_COLUMNS = ("match_id", "ply", "move_number", "is_player", "uci", "eval_before_cp", "mate_before", "cpl",
                "points_lost", "best_move", "epd_before")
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
class Line:
    """What follows a move if both sides play their best; `cp` is for the side that made the move."""

    cp: int
    moves: tuple[str, ...]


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
    also_good: tuple[str, ...] = ()         # other moves to accept
    replies: Mapping[str, str] = field(default_factory=dict)    # the opponent's best answer to a move
    lines: Mapping[str, Line] = field(default_factory=dict)     # what follows an accepted move or the one played
    allows_mate: bool = False               # blunders: the move played allowed a forced mate
    cost: float = 0.0                       # centipawns lost by the move played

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
        if not board.gives_check(move):
            continue
        board.push(move)
        if board.is_checkmate():
            mates.append(move.uci())
        board.pop()
    return mates


def forced_mates_in_2(board: chess.Board) -> dict[str, str]:
    """Every move that mates next turn whatever the opponent does, with the defence that is hardest to meet."""
    keys = {}
    for move in list(board.legal_moves):
        board.push(move)
        answers = {}
        for reply in list(board.legal_moves):
            board.push(reply)
            answers[reply.uci()] = len(mating_moves(board))
            board.pop()
            if not answers[reply.uci()]:
                break
        board.pop()
        if answers and all(answers.values()):
            keys[move.uci()] = min(answers, key=lambda reply: (answers[reply], reply))
    return keys


def captured_value(board: chess.Board, move: chess.Move) -> int:
    victim = board.piece_at(move.to_square) if board.is_capture(move) else None
    return PIECE_VALUE[victim.piece_type] if victim else 0


def find_candidates(moves: Iterable[Mapping[str, str]], games: Iterable[Mapping[str, str]]) -> list[Puzzle]:
    """Every position that fits a theme; all but the mates in one and stalemates still need checking.

    A position can fit two themes (a missed capture that was also a blunder).
    """
    by_id = {g["match_id"]: g for g in games}
    moves = list(moves)
    by_ply = {(m["match_id"], int(m["ply"])): m for m in moves}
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
        mate_in = int(row["mate_before"]) * pov if row["mate_before"] else None
        mates = mating_moves(board) if mate_in == 1 else []
        best = row["best_move"]
        also_mate: tuple[str, ...] = ()
        themes = []
        if after.is_stalemate() and float(row["eval_before_cp"]) * pov >= WINNING_CP and best:
            themes.append(STALEMATE)
        elif mates:
            themes.append(MATE)
        elif mate_in == 2 and best:
            themes.append(MATE_IN_2)
        elif best and best != row["uci"] and mate_in is None:
            if (
                float(row["cpl"]) >= MIN_CAPTURE_LOSS_CP
                and not board.is_capture(played)
                and captured_value(board, chess.Move.from_uci(best)) >= MIN_PIECE_VALUE
            ):
                themes.append(CAPTURE)
            if (
                float(row["points_lost"]) >= MIN_BLUNDER_LOSS and float(row["eval_before_cp"]) * pov >= NOT_LOST_CP
                and _loses_something(after, by_ply.get((row["match_id"], int(row["ply"]) + 1)), pov)
            ):
                themes.append(BLUNDER)
        if mates:
            best = best if best in mates else mates[0]
            also_mate = tuple(m for m in mates if m != best)

        game = by_id[row["match_id"]]
        found += [Puzzle(
            theme=theme, match_id=row["match_id"], date=game["date"], opponent=opponent_label(game),
            ply=int(row["ply"]), move_number=int(row["move_number"]), epd=row["epd_before"],
            played=row["uci"], solution=best, also_mate=also_mate, cost=float(row["cpl"]),
        ) for theme in themes]
    return found


def _loses_something(after: chess.Board, reply_row: Mapping[str, str] | None, pov: int) -> bool:
    """Can the opponent now take a piece or force mate? `reply_row` is the next row of the table."""
    if reply_row is None or not reply_row["best_move"]:
        return False
    if reply_row["mate_before"] and int(reply_row["mate_before"]) * pov < 0:
        return True
    return captured_value(after, chess.Move.from_uci(reply_row["best_move"])) >= MIN_PIECE_VALUE


# --------------------------------------------------------------------------
# Checking candidates
# --------------------------------------------------------------------------


def engine_env(environ: Mapping[str, str]) -> dict[str, str]:
    """The Duolingo credentials loaded from .env are none of the engine's business."""
    return {k: v for k, v in environ.items() if not k.upper().startswith("DUOLINGO_")}


# (move, centipawns for the side to move, the best answer to it or None), best first
Lines = list[tuple[str, int, str | None]]


def _moves_and_answers(engine: chess.engine.SimpleEngine, board: chess.Board, nodes: int, lines: int) -> Lines:
    # A new `game` clears the hash, so results do not depend on the order of the positions.
    infos = engine.analyse(board, chess.engine.Limit(nodes=nodes), multipv=lines, game=object())
    return [(i["pv"][0].uci(), i["score"].pov(board.turn).score(mate_score=MATE_SCORE),
             i["pv"][1].uci() if len(i["pv"]) > 1 else None) for i in infos]


def _best_line(engine: chess.engine.SimpleEngine, board: chess.Board, nodes: int, lines: int) -> tuple[int, str] | None:
    """The score and the moves of the last search that was finished: one that is cut short names only a move or two."""
    last: chess.engine.InfoDict = {}
    with engine.analysis(board, chess.engine.Limit(nodes=nodes), game=object()) as analysis:
        for info in analysis:
            if info.get("pv") and "score" in info and info.get("multipv", 1) == 1 and not (info.get("lowerbound") or info.get("upperbound")):
                last = info
    if not last:
        return None
    return last["score"].pov(board.turn).score(mate_score=MATE_SCORE), " ".join(m.uci() for m in last["pv"][:LINE_PLIES[1]])


def _search(command: str | list[str], epds: list[str], nodes: int, lines: int, read: Callable = _moves_and_answers) -> tuple[str, dict]:
    """The engine's name, and what `read` takes from the search of each position."""
    found = {}
    with chess.engine.SimpleEngine.popen_uci(command, env=engine_env(os.environ)) as engine:
        engine.configure({"Threads": 1, "Hash": 16})
        for epd in epds:
            found[epd] = read(engine, chess.Board(f"{epd} 0 1"), nodes, lines)
        return engine.id.get("name", "unknown engine"), found


def _cached(cache_path: Path, key: str, epds: Iterable[str], compute: Callable[[list[str]], dict]) -> dict:
    """Results by position, from the cache file where possible."""
    cache = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.is_file() else {}
    known = cache.get(key, {})
    epds = sorted(set(epds))
    todo = [epd for epd in epds if epd not in known]
    if todo:
        known.update(compute(todo))
        cache[key] = dict(sorted(known.items()))
        atomic_write_json(cache_path, cache)
    return {epd: known[epd] for epd in epds}


def _search_all(
    command: str | list[str], epds: Iterable[str], cache_path: Path, *, nodes: int, lines: int, read: Callable, what: str,
    workers: int = 8, log: Callable[[str], None] = print,
) -> dict:
    """What `read` takes from each position's search, cached per engine version and search settings."""
    epds = set(epds)
    if not epds:
        return {}
    try:
        engine_name, _ = _search(command, [], nodes, lines)
    except (OSError, chess.engine.EngineError) as exc:
        raise ConfigError(
            f"Could not start Stockfish ({command}): {exc}. Set STOCKFISH_PATH, or use --no-engine to skip the "
            "puzzles that need it."
        ) from exc

    def compute(todo: list[str]) -> dict:
        n = max(1, min(workers, (os.cpu_count() or 2) // 2, len(todo)))
        log(f"Searching {len(todo)} position(s) with {engine_name}...")
        found = {}
        with ThreadPoolExecutor(n) as pool:
            for _, part in pool.map(lambda i: _search(command, todo[i::n], nodes, lines, read), range(n)):
                found.update(part)
        return found

    return _cached(cache_path, f"{engine_name} | nodes={nodes} | lines={lines} | {what}", epds, compute)


def search_positions(command: str | list[str], epds: Iterable[str], cache_path: Path, **options) -> dict[str, Lines]:
    """The best `lines` moves of each position."""
    found = _search_all(command, epds, cache_path, read=_moves_and_answers, what="with answers", **options)
    return {epd: [tuple(line) for line in position] for epd, position in found.items()}


def lines_after(
    command: str | list[str], moves: Iterable[tuple[str, str, bool]], cache_path: Path, *, nodes: int = LINE_NODES, **options,
) -> dict[tuple[str, str], Line]:
    """What follows each (position, move, whether it is a good one). Moves that end the game are left out."""
    after = {}
    for epd, uci, good in moves:
        board = chess.Board(f"{epd} 0 1")
        board.push_uci(uci)
        if not board.is_game_over():
            after[epd, uci] = board.epd(), good
    found = _search_all(command, (epd for epd, _ in after.values()), cache_path, nodes=nodes, lines=1, read=_best_line, what="best complete line", **options)
    return {(epd, uci): Line(-found[then][0], readable_line(chess.Board(f"{epd} 0 1"), uci, found[then][1].split(), good))
            for (epd, uci), (then, good) in after.items() if found[then]}


def readable_line(board: chess.Board, answer: str, moves: Sequence[str], good: bool = True) -> tuple[str, ...]:
    """The moves after `answer`, up to a point where nothing is being taken.

    It reads on while the pieces do not show yet why the answer is good (it has given something up) or bad
    (it has not lost anything). If they never do, it stops at the first quiet point.
    """
    shortest, longest = LINE_PLIES
    side, before = board.turn, _lead(board, board.turn)
    board.push_uci(answer)
    quiet = None
    for i, uci in enumerate(moves[:longest]):
        move = chess.Move.from_uci(uci)
        if i >= shortest and not (board.is_capture(move) or move.promotion or board.is_check()):
            quiet = i if quiet is None else quiet
            if (_lead(board, side) >= before) == good:
                return tuple(moves[:i])
        board.push(move)
    settled = board.is_checkmate() or (_lead(board, side) >= before) == good
    return tuple(moves[:longest if settled else quiet or longest])


def _lead(board: chess.Board, side: chess.Color) -> int:
    """How many points of pieces a side has more than the other."""
    return sum(PIECE_VALUE[p.piece_type] * (1 if p.color == side else -1) for p in board.piece_map().values())


def add_lines(puzzles: list[Puzzle], command: str | list[str], cache_path: Path, **options) -> list[Puzzle]:
    """Fill `lines` for every accepted move and for the one from the game."""
    wanted = [{m: True for m in (p.solution, *p.also_good)} | {p.played: False} for p in puzzles]
    found = lines_after(command, ((p.epd, m, good) for p, moves in zip(puzzles, wanted) for m, good in moves.items()), cache_path, **options)
    return [replace(p, lines={m: found[p.epd, m] for m in moves if (p.epd, m) in found}) for p, moves in zip(puzzles, wanted)]


def check_positions(command: str | list[str], epds: Iterable[str], cache_path: Path, **options) -> dict[str, Check]:
    found = search_positions(command, epds, cache_path, nodes=CHECK_NODES, lines=2, **options)
    return {epd: Check(*lines[0][:2], lines[1][1] if len(lines) > 1 else None) for epd, lines in found.items()}


def keep_forced_mates(puzzles: Iterable[Puzzle], cache_path: Path) -> list[Puzzle]:
    """Mates in two that hold against every defence, where the move played was not one of them."""
    puzzles = list(puzzles)
    proofs = _cached(cache_path, "rules | forced mates in 2", (p.epd for p in puzzles),
                     lambda todo: {epd: forced_mates_in_2(chess.Board(f"{epd} 0 1")) for epd in todo})
    kept = []
    for p in puzzles:
        keys = proofs[p.epd]
        if keys and p.played not in keys:
            solution = p.solution if p.solution in keys else next(iter(keys))
            kept.append(replace(p, solution=solution, also_good=tuple(k for k in keys if k != solution), replies=keys))
    return kept


def add_winning_moves(
    puzzles: list[Puzzle], command: str | list[str], cache_path: Path, **options,
) -> list[Puzzle]:
    """Fill `also_good`: a won position usually has more than one good move."""
    found = search_positions(command, (p.epd for p in puzzles), cache_path,
                             nodes=ALL_MOVES_NODES, lines=MAX_LINES, **options)
    result = []
    for p in puzzles:
        best = winning_chances(found[p.epd][0][1])
        good = tuple(m for m, cp, _ in found[p.epd]
                     if m not in (p.solution, p.played) and best - winning_chances(cp) < STILL_WINNING)
        result.append(replace(p, also_good=good))
    return result


def keep_avoidable_blunders(
    puzzles: Iterable[Puzzle], command: str | list[str], cache_path: Path, **options,
) -> list[Puzzle]:
    """Blunders that a search of every move confirms, in positions where most moves are not safe."""
    by_game = defaultdict(list)
    for p in puzzles:
        by_game[p.match_id].append(p)
    costliest = [p for ps in by_game.values() for p in sorted(ps, key=lambda p: (-p.cost, p.ply))[:BLUNDERS_CHECKED]]
    found = search_positions(command, (p.epd for p in costliest), cache_path,
                             nodes=ALL_MOVES_NODES, lines=MAX_LINES, **options)
    kept = []
    for p in costliest:
        lines = found[p.epd]
        best_move, best_cp, _ = lines[0]
        loss = {m: winning_chances(best_cp) - winning_chances(cp) for m, cp, _ in lines}
        safe = [m for m in loss if loss[m] < MIN_GAP]
        if loss.get(p.played, 0) < MIN_GAP or len(safe) > MAX_SAFE_SHARE * p.board().legal_moves.count():
            continue
        kept.append(replace(
            p, solution=best_move, also_good=tuple(m for m in safe if m != best_move),
            replies={m: reply for m, _, reply in lines if m not in safe and reply},
            allows_mate=any(m == p.played and cp <= 1000 - MATE_SCORE for m, cp, _ in lines),
            check=Check(best_move, best_cp, None),
        ))
    return kept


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


def select(puzzles: Iterable[Puzzle], per_game: int, seen: set[str] | None = None) -> list[Puzzle]:
    """Newest first, at most `per_game` per game and theme, and never the same position twice.

    Missed mates come in runs of near-identical positions, so a game contributes
    its best ones: those with the fewest answers, captures with the widest margin.
    Positions in `seen` are skipped, and the chosen ones are added to it.
    """
    seen = set() if seen is None else seen

    def quality(p: Puzzle) -> tuple:
        return (len(p.also_mate) + len(p.also_good), -(p.check.gap if p.check else 0), p.ply)

    by_game: dict[tuple[str, str], list[Puzzle]] = defaultdict(list)
    for p in puzzles:
        by_game[p.theme, p.match_id].append(p)
    newest_first = sorted(by_game.values(), key=lambda ps: (ps[0].date, ps[0].match_id), reverse=True)

    chosen = []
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
    if p.theme == MATE_IN_2:
        line = [solution, chess.Move.from_uci(p.replies[p.solution])]
        after = board.copy()
        for move in line:
            after.push(move)
        line.append(chess.Move.from_uci(mating_moves(after)[0]))
        return ("Force checkmate in two moves. Play the first one.",
                f"{board.variation_san(line)}. In the game you played {played_san}.",
                "You played this in the game, but it does not force mate in two.")
    if p.theme == BLUNDER:
        return ("Careful: most moves here lose something. Find one that is safe.",
                f"Stockfish's choice ({format_eval(p.check.best_cp)}). In the game you played {played_san}"
                f"{_what_it_allowed(p)}.",
                "You played this in the game.")
    victim = chess.piece_name(board.piece_at(solution.to_square).piece_type)
    rest = f"; the next best move is {format_eval(p.check.second_cp)}" if p.check.second_cp is not None else ""
    return ("Find the best capture.",
            f"This takes the {victim} ({format_eval(p.check.best_cp)}{rest}). In the game you played {played_san}.",
            "You played this in the game, but there was a piece to take.")


def _what_it_allowed(p: Puzzle) -> str:
    after = p.board()
    after.push(chess.Move.from_uci(p.played))
    if p.played not in p.replies:
        return ""
    reply = chess.Move.from_uci(p.replies[p.played])
    if p.allows_mate:
        return f", which allowed a forced mate starting with {after.san(reply)}"
    victim = after.piece_at(reply.to_square) if after.is_capture(reply) else None
    taking = f", taking the {chess.piece_name(victim.piece_type)}" if victim else ""
    return f", which allowed {after.san(reply)}{taking}"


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
    data_dir: Path, *, engine: str | list[str] | None, per_game: int = 1, themes: Sequence[str] = THEMES,
    log: Callable[[str], None] = print,
) -> PuzzleReport:
    """Find, check and choose the puzzles. With ``engine=None``, ENGINE_THEMES are left out."""
    data_dir = Path(data_dir)
    cache_path = data_dir / "cache" / "puzzle_checks.json"
    candidates = find_candidates(
        read_table(data_dir / "analysis" / "moves.csv", MOVE_COLUMNS),
        read_table(data_dir / "analysis" / "games.csv", GAME_COLUMNS),
    )
    report = PuzzleReport()
    report.captures_found = sum(p.theme == CAPTURE for p in candidates)
    by_theme = {theme: [p for p in candidates if p.theme == theme] for theme in themes
                if engine is not None or theme not in ENGINE_THEMES}
    if by_theme.get(MATE_IN_2):
        by_theme[MATE_IN_2] = keep_forced_mates(by_theme[MATE_IN_2], cache_path)
    if engine is not None:
        if by_theme.get(CAPTURE):
            checks = check_positions(engine, (p.epd for p in by_theme[CAPTURE]), cache_path, log=log)
            by_theme[CAPTURE] = keep_clear_captures(by_theme[CAPTURE], checks)
            report.captures_clear = len(by_theme[CAPTURE])
        if by_theme.get(STALEMATE):
            by_theme[STALEMATE] = add_winning_moves(by_theme[STALEMATE], engine, cache_path, log=log)
        if by_theme.get(BLUNDER):
            by_theme[BLUNDER] = keep_avoidable_blunders(by_theme[BLUNDER], engine, cache_path, log=log)

    seen: set[str] = set()
    for theme, puzzles in by_theme.items():
        report.puzzles[theme] = select(puzzles, per_game, seen)
        if engine is not None and theme not in (MATE, MATE_IN_2):          # a forced mate explains itself
            report.puzzles[theme] = add_lines(report.puzzles[theme], engine, cache_path, log=log)
        report.counts[theme] = len(report.puzzles[theme])
    return report


def write_puzzles(data_dir: Path, report: PuzzleReport) -> None:
    """Write data/puzzles/ for lichess. Files of themes that were not collected are left alone."""
    for theme, puzzles in report.puzzles.items():
        if theme in LICHESS_THEMES:
            report.files += write_theme(Path(data_dir) / "puzzles", theme, puzzles)


def export_puzzles(data_dir: Path, **options) -> PuzzleReport:
    report = collect_puzzles(data_dir, themes=LICHESS_THEMES, **options)
    write_puzzles(data_dir, report)
    return report
