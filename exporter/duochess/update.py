"""`cli.py update`: everything after playing some games, in one go."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import Callable

from .puzzles import TITLES, PuzzleReport, engine_env, opponent_label, read_table
from .settings import REPO_ROOT, ConfigError, load_move_labels
from .store import RawStore

COLUMNS = ("match_id", "sequence", "date", "player_result", "player_moves", "player_blunder", "opponent_accuracy_endgame",
           "opponent_type", "bot_family", "bot_level")
RESULTS = {"win": "won", "draw": "drew", "loss": "lost"}
MAX_LISTED = 15


class AnalysisError(Exception):
    """The Julia analysis stopped; it has already printed why."""

    def __init__(self, returncode: int) -> None:
        self.returncode = returncode
        super().__init__(f"the analysis stopped with exit code {returncode}")


def analysed_games(data_dir: Path) -> dict[str, dict[str, str]]:
    """games.csv by match id; empty before the first analysis, or when an older version made it."""
    path = Path(data_dir) / "analysis" / "games.csv"
    if not path.is_file():
        return {}
    games = read_table(path, ("match_id",))
    needed = {*COLUMNS, *(f"player_{label['id']}" for label in load_move_labels()["labels"])}
    return {g["match_id"]: g for g in games} if games and needed <= set(games[0]) else {}


def analysis_is_current(data_dir: Path) -> bool:
    exported = {str(envelope["matchId"]) for _, envelope in RawStore(data_dir).iter_envelopes()}
    return (Path(data_dir) / "analysis" / "moves.csv").is_file() and exported == set(analysed_games(data_dir))


def run_analysis(data_dir: Path, *, stockfish: str | None = None, run: Callable = subprocess.run) -> None:
    julia = shutil.which("julia")
    if julia is None:
        raise ConfigError("Julia not found on PATH: see Setup in README.md.")
    command = [julia, f"--project={REPO_ROOT / 'analysis'}", str(REPO_ROOT / "analysis" / "scripts" / "analyze.jl"),
               "--data-dir", str(Path(data_dir).resolve())]
    if stockfish:
        command += ["--stockfish", stockfish]
    sys.stdout.flush()      # keep our lines ahead of Julia's when the output goes to a file
    done = run(command, env=engine_env(os.environ), check=False)
    if done.returncode:
        raise AnalysisError(done.returncode)


def _blunder_rate(games: list[dict[str, str]]) -> float | None:
    moves = sum(int(g["player_moves"]) for g in games)
    return 100 * sum(int(g["player_blunder"]) for g in games) / moves if moves else None


def summary(before: dict[str, dict], after: dict[str, dict], report: PuzzleReport) -> str:
    """What changed since the last analysis."""
    if not before:
        return f"First analysis: {len(after)} games."
    new = sorted((g for mid, g in after.items() if mid not in before), key=lambda g: int(g["sequence"]))
    if not new:
        return f"No new games since last time ({len(after)} in total)."

    results = Counter(g["player_result"] for g in new)
    tally = ", ".join(f"{results[r]} {word}" for r, word in (("win", "won"), ("draw", "drawn"), ("loss", "lost")) if results[r])
    lines = [f"{len(new)} new game{'s' if len(new) != 1 else ''} since last time: {tally}."]
    for g in new[-MAX_LISTED:]:
        n = int(g["player_blunder"])
        lines.append(f"  {g['date'] or 'undated'}  {RESULTS[g['player_result']]:5} against {opponent_label(g)}: "
                     f"{n} blunder{'s' if n != 1 else ''} in {g['player_moves']} moves")
    if len(new) > MAX_LISTED:
        lines.append(f"  (the latest {MAX_LISTED} of {len(new)})")

    now, earlier = _blunder_rate(new), _blunder_rate(list(before.values()))
    if now is not None and earlier is not None:
        lines.append(f"Blunders per 100 moves: {now:.1f} in the new games, {earlier:.1f} before.")
        if len(new) < 10:
            lines.append("  (A few games say little: this number swings a lot.)")

    ids = {g["match_id"] for g in new}
    counts = {theme: sum(p.match_id in ids for p in puzzles) for theme, puzzles in report.puzzles.items()}
    themes = ", ".join(f"{TITLES[t].lower()}: {n}" for t, n in counts.items() if n)
    lines.append(f"New puzzles: {sum(counts.values())}" + (f" ({themes})" if themes else ""))
    return "\n".join(lines)
