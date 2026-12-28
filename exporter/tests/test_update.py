from __future__ import annotations

import shutil
import subprocess

import pytest

import cli
from duochess import update
from duochess.puzzles import CAPTURE, MATE, PuzzleReport
from duochess.settings import ConfigError, load_move_labels
from test_puzzles import MISSED_MATE, find, game, write_tables

LABELS = {f"player_{label['id']}": 0 for label in load_move_labels()["labels"]}
ROW = {**LABELS, "player_moves": 40, "player_blunder": 4, "opponent_accuracy_endgame": 78.5}


def played(match_id, sequence, **more):
    return {k: str(v) for k, v in game(match_id, sequence=sequence, **{**ROW, **more}).items()}


BEFORE = {"m0": played("m0", 1)}


def test_summary_describes_only_the_new_games():
    after = {**BEFORE, "m2": played("m2", 3, player_result="loss", player_blunder=1),
             "m1": played("m1", 2, kind="pvp", family="", level="")}
    report = PuzzleReport(puzzles={MATE: find(MISSED_MATE), CAPTURE: []})     # from m1
    assert update.summary(BEFORE, after, report).splitlines() == [
        "2 new games since last time: 1 won, 1 lost.",
        "  2026-01-02  won   against Opponent: 4 blunders in 40 moves",
        "  2026-01-02  lost  against Neural v2 500: 1 blunder in 40 moves",
        "Blunders per 100 moves: 6.2 in the new games, 10.0 before.",
        "  (A few games say little: this number swings a lot.)",
        "New puzzles: 1 (mate in 1: 1)",
    ]
    assert update.summary(BEFORE, BEFORE, report) == "No new games since last time (1 in total)."
    assert update.summary({}, after, report) == "First analysis: 3 games."


@pytest.mark.parametrize("missing", ["player_blunder", "player_forced"])      # before the labels; before a new label
def test_tables_of_an_older_version_count_as_not_analysed(tmp_path, missing):
    old = {k: v for k, v in played("m1", 1).items() if k != missing}
    write_tables(tmp_path, [MISSED_MATE], [old])
    assert update.analysed_games(tmp_path) == {}
    write_tables(tmp_path, [MISSED_MATE], [played("m1", 1)])
    assert list(update.analysed_games(tmp_path)) == ["m1"]


def test_analysis_runs_without_credentials(tmp_path, monkeypatch):
    monkeypatch.setenv("DUOLINGO_JWT", "secret")
    monkeypatch.setattr(shutil, "which", lambda name: "/bin/julia")
    calls = []

    def run(command, *, env, check):
        calls.append((command, env))
        return subprocess.CompletedProcess(command, 3)

    with pytest.raises(update.AnalysisError) as error:
        update.run_analysis(tmp_path, stockfish="sf", run=run)
    [(command, env)] = calls
    assert error.value.returncode == 3 and "DUOLINGO_JWT" not in env
    assert command[-4:] == ["--data-dir", str(tmp_path.resolve()), "--stockfish", "sf"]
    monkeypatch.setattr(shutil, "which", lambda name: None)
    with pytest.raises(ConfigError, match="Julia not found"):
        update.run_analysis(tmp_path)


@pytest.fixture
def offline(monkeypatch, synthetic_store):
    """`update --offline` on the synthetic games, with a stand-in for the Julia analysis."""
    monkeypatch.setattr(cli, "load_dotenv", lambda path: [])
    monkeypatch.setenv("STOCKFISH_PATH", "not-started-unless-there-are-captures")
    ids = [str(e["matchId"]) for _, e in synthetic_store.iter_envelopes()]
    runs = []

    def analysis(data_dir, stockfish=None):
        runs.append(data_dir)
        rows = [{**MISSED_MATE, "match_id": m, "ply": 1, "uci": "e2e4", "best_move": "e2e4", "mate_before": "",
                 "epd_before": "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq -"} for m in ids]
        write_tables(data_dir, rows, [game(m, sequence=i, **ROW) for i, m in enumerate(ids)])

    monkeypatch.setattr(cli, "run_analysis", analysis)
    return synthetic_store.data_dir, runs, len(ids)


def test_update_offline_analyses_only_when_needed(offline, capsys):
    data, runs, count = offline
    command = ["--data-dir", str(data), "update", "--offline"]
    assert cli.main(command) == 0
    out = capsys.readouterr().out
    assert f"First analysis: {count} games." in out and len(runs) == 1
    assert (data / "games.pgn").is_file() and (data / "chess.html").is_file()
    assert cli.main(command) == 0
    out = capsys.readouterr().out
    assert "Every game is analysed already" in out and "No new games since last time" in out and len(runs) == 1
    assert cli.main([*command, "--force"]) == 0 and len(runs) == 2


def test_update_stops_when_the_analysis_fails(offline, capsys, monkeypatch):
    data, _, _ = offline

    def fail(*args, **kwargs):
        raise update.AnalysisError(3)

    monkeypatch.setattr(cli, "run_analysis", fail)
    assert cli.main(["--data-dir", str(data), "update", "--offline"]) == cli.EXIT_ANALYSIS
    assert "STOP" in capsys.readouterr().err and not (data / "chess.html").exists()
