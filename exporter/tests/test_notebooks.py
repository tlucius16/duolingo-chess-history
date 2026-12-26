"""The three notebooks: no typed-in numbers, no stored outputs, and they run on the synthetic games."""

import json
import re

import pytest

from duochess.settings import REPO_ROOT

NOTEBOOKS = REPO_ROOT / "notebooks"
NAMES = ["strengths", "weaknesses", "improvements"]
TESTDATA = REPO_ROOT / "testdata"


def cells(name):
    return json.loads((NOTEBOOKS / f"{name}.ipynb").read_text(encoding="utf-8"))["cells"]


def test_there_is_a_notebook_for_each_side():
    assert sorted(p.stem for p in NOTEBOOKS.glob("*.ipynb")) == sorted(NAMES)


@pytest.mark.parametrize("name", NAMES)
def test_no_number_is_typed_into_a_cell(name):
    """Thresholds belong in config/, results are computed: a digit in a cell would go stale."""
    found = [line for cell in cells(name) for line in "".join(cell["source"]).splitlines() if re.search(r"\d", line)]
    assert found == []


@pytest.mark.parametrize("name", NAMES)
def test_no_results_are_stored(name):
    """Outputs are personal data."""
    code = [c for c in cells(name) if c["cell_type"] == "code"]
    assert code and all(c["outputs"] == [] and c["execution_count"] is None for c in code)


@pytest.fixture
def ci(monkeypatch):
    for module in ("pandas", "matplotlib", "IPython"):
        pytest.importorskip(module, reason="needs requirements-notebook.txt")
    import matplotlib

    matplotlib.use("Agg")
    monkeypatch.syspath_prepend(str(NOTEBOOKS))
    import chess_insights

    return chess_insights


@pytest.mark.parametrize("name", NAMES)
def test_runs_on_the_synthetic_games(name, monkeypatch):
    """Five games are too few for most comparisons, so this also covers the 'not enough yet' answers."""
    nbformat = pytest.importorskip("nbformat", reason="needs requirements-notebook.txt")
    nbclient = pytest.importorskip("nbclient", reason="needs requirements-notebook.txt")
    pytest.importorskip("ipykernel", reason="needs requirements-notebook.txt")
    monkeypatch.setenv("DUOCHESS_DATA", str(TESTDATA))
    notebook = nbformat.read(NOTEBOOKS / f"{name}.ipynb", as_version=4)
    nbclient.NotebookClient(notebook, timeout=120, resources={"metadata": {"path": str(NOTEBOOKS)}}).execute()
    text = json.dumps(notebook.cells)
    assert "**5 games**" in text
    assert "Traceback" not in text and "nan%" not in text


def test_counts_agree_with_the_tables(ci):
    d = ci.load(TESTDATA)
    table = d.label_table()
    assert table["your moves"].sum() == len(d.mine) == d.games.player_moves.sum()
    per_game = d.labels_per_game()
    assert per_game[list(d.labels.title)].sum(axis=1).sum() == len(d.mine)
    assert d.lost_points.points.sum() == (1 - d.games.player_score).sum()       # every lost point has one cause
    assert d.area_points().sum() == d.lost_points.points.sum()


def test_accuracy_table(ci):
    d = ci.load(TESTDATA)
    t = d.accuracy()
    assert t.you["all games"] == pytest.approx(d.games.player_accuracy.mean())
    assert t.opponents["all games"] == pytest.approx(d.games.opponent_accuracy.mean())
    assert t.games["all games"] == 5 and t.games[["games you won", "games you drew", "games you lost"]].sum() == 5
    assert t.games["openings"] == 5 and t.opponents["openings"] == pytest.approx(d.games.opponent_accuracy_opening.mean())


def test_forced_moves_do_not_count_as_skill(ci):
    d = ci.load(TESTDATA)
    forced = d.moves[d.moves.label == "forced"]
    assert len(forced) > 0 and len(ci.with_a_choice(d.moves)) == len(d.moves) - len(forced)
    played = d.skills.loc[[f"Careful play in the {phase}" for phase in ci.PHASES]]
    assert played.your_chances.sum() == len(ci.with_a_choice(d.mine))
    assert played.their_chances.sum() == len(ci.with_a_choice(d.theirs))


def test_an_old_analysis_is_refused(ci, tmp_path):
    (tmp_path / "analysis").mkdir()
    with pytest.raises(FileNotFoundError, match="exporter/cli.py update"):
        ci.load(tmp_path)


@pytest.mark.parametrize("epd, move, won", [
    ("4k3/8/8/3r4/8/2N5/8/4K3 w - -", "c3d5", 5),                   # a free rook
    ("4k3/8/2p5/3p4/8/2N5/8/4K3 w - -", "c3d5", -2),                # a knight for a pawn
    ("4k3/8/4q3/8/8/4Q3/8/4K3 w - -", "e3e6", 9),                   # the queen is not protected
    ("4k3/5p2/4q3/8/8/4Q3/8/4K3 w - -", "e3e6", 0),                 # an even trade
    ("4k3/8/8/3pP3/8/8/8/4K3 w - d6", "e5d6", 1),                   # en passant
    ("4k3/8/8/8/8/8/8/4K3 w - -", "e1e2", 0),
])
def test_what_a_capture_wins(ci, epd, move, won):
    assert ci.best_move_wins(epd, move) == won


def test_a_perfect_score_in_a_few_games_is_not_called_clear(ci):
    """Winning five of five proves little when you win most games anyway."""
    import numpy as np
    import pandas as pd

    d = ci.load(TESTDATA)
    settings = {**d.settings, "samples": {**d.settings["samples"], "games_per_opening": 5}}

    def with_games(lines):
        score = np.concatenate([[1.0] * won + [0.0] * lost for won, lost in lines.values()])
        line = np.repeat(list(lines), [sum(n) for n in lines.values()])
        fake = ci.Data(games=d.games, moves=d.moves, by_level=d.by_level, labels=d.labels, rules=d.rules, settings=settings, analysis=d.analysis)
        fake.__dict__["course"] = pd.DataFrame({"line": line, "player_color": "white", "player_score": score, "after_opening": 0.0})
        return fake

    lucky = with_games({"few": (5, 0), "rest": (78, 22)})
    assert lucky.clear_openings(good=True) == []
    real = with_games({"many": (38, 2), "rest": (50, 50)})
    assert real.clear_openings(good=True) == ["many"] and real.clear_openings(good=False) == ["rest"]
