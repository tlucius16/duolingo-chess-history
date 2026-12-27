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


def test_rating_from_results(ci):
    import rating

    even = rating.performance([900, 900, 800, 1000], [1, 0, 1, 0], 0.95)
    assert even.rating == pytest.approx(900, abs=30) and even.low < 800 and even.high > 1000
    # Three points out of four are worth 400 * log10(3) = 191 points; the added draw takes a little off.
    many = rating.performance([1000] * 80, [1, 1, 1, 0] * 20, 0.95)
    assert many.rating == pytest.approx(1191, abs=8)
    assert many.high - many.low < even.high - even.low
    won, lost = (rating.performance([900] * 5, [points] * 5, 0.95) for points in (1, 0))
    assert 900 < won.low < won.rating < won.high < 900 + rating.REACH          # winning everything still has an upper end
    assert won.rating - 900 == pytest.approx(900 - lost.rating, abs=1)
    assert rating.performance([900] * 100, [1] * 100, 0.95).high < 900 + rating.REACH
    assert rating.expected(1000, 1000) == 0.5 and rating.expected(1400, 1000) == pytest.approx(10 / 11)


def test_the_range_is_as_wide_as_promised(ci):
    import rating

    needed = rating.games_needed(100, 0.95)
    e = rating.performance([1000] * needed, [i % 2 for i in range(needed)], 0.95)
    assert (e.high - e.low) / 2 == pytest.approx(100, abs=5)


def rated(ci, results, opponent=900.0, days=1):
    """The synthetic data with other games: one a day (or every few), against people of the same rating."""
    import pandas as pd

    d = ci.load(TESTDATA)
    points = {"win": 1.0, "draw": 0.5, "loss": 0.0}
    d.games = pd.DataFrame({
        "match_id": [f"g{i}" for i in range(len(results))], "opponent_type": "pvp", "opponent_rating": opponent,
        "player_result": results, "player_score": [points[r] for r in results], "player_accuracy": 70.0, "opponent_accuracy": 60.0,
        "timestamp": pd.Timestamp("2026-01-01") + pd.to_timedelta([days * i for i in range(len(results))], unit="D"),
        "sequence": range(len(results))})
    return d


def test_no_estimate_from_too_few_games(ci):
    d = ci.load(TESTDATA)
    assert list(d.ratings.opponent_rating) == [450] * 3 and set(d.games.opponent_type) == {"pvp", "bot"}      # bots have no rating of their own
    assert d.ratings.estimate.isna().all() and "no estimate yet" in d.rating_line() and "you have 3" in d.rating_line()
    assert d.rating_table().empty and d.rating_verdict() == []
    d.games = d.games[d.games.opponent_type == "bot"]
    del d.ratings
    assert d.ratings.empty and "you have 0" in d.rating_line() and d.rating_table().empty


def test_estimate_uses_the_latest_games(ci):
    s = ci.load(TESTDATA).settings["rating"]
    t = rated(ci, ["win", "loss"] * s["latest_games"]).ratings
    assert t.used.max() == s["latest_games"] and t.estimate.first_valid_index() == s["fewest_games"] - 1
    assert t.estimate.iloc[-1] == pytest.approx(900, abs=1)
    old = rated(ci, ["loss"] * 10 + ["win", "loss"] * 5, days=s["within_days"] // 10)          # the lost games are too old by the end
    assert old.ratings.used.iloc[-1] < 12 and old.ratings.estimate.iloc[-1] > old.ratings.estimate.iloc[10] + 100
    undated = rated(ci, ["win", "loss"] * 5)
    undated.games["timestamp"] = undated.games.timestamp.where(undated.games.sequence > 2)
    assert undated.ratings.used.iloc[-1] == 10


@pytest.mark.parametrize("shown, verdict", [(900, "**fits**"), (1500, "**higher**"), (300, "**lower**")])
def test_estimate_against_duolingos_number(ci, shown, verdict):
    import pandas as pd

    d = rated(ci, ["win", "draw", "loss"] * 4)
    d.shown = pd.Series([850.0, shown], index=pd.to_datetime(["2026-01-01", "2026-01-12"]))
    lines = d.rating_verdict()
    assert len(lines) == 3 and verdict in lines[1] and "more games" in lines[2]
    table = d.rating_table().value
    assert table["Duolingo's own rating"] == f"{shown:,}" and table["estimate from your results"] == "900" and table["won, drawn, lost"] == "4, 4, 4"
    ci.rating_chart(d, "title")


def against_bots(ci, bots, own=(900.0,)):
    """The synthetic data with games against bots instead: (family, level, your points in each game, the bot's accuracy)."""
    import pandas as pd

    d = ci.load(TESTDATA)
    d.games = pd.DataFrame([{"opponent_type": "bot", "bot_family": family, "bot_level": level, "player_score": points, "opponent_accuracy": accuracy,
                             "opponent_rating": None, "sequence": 0} for family, level, scores, accuracy in bots for points in scores])
    d.shown = pd.Series(own, index=pd.date_range("2026-01-01", periods=len(own)), dtype=float)
    return d


def test_bots_are_rated_by_your_results(ci):
    fewest = ci.load(TESTDATA).settings["rating"]["fewest_games_per_bot"]
    even, enough = [1, 0] * fewest, [1] * fewest
    d = against_bots(ci, [("Even", 3, even, 50.0), ("Weak", 1, enough, 80.0), ("Strong", 9, [0] * fewest, 60.0), ("Rare", 5, [1, 0], 55.0)],
                     own=(700.0, 900.0))
    t = d.bot_ratings
    assert list(t.index) == ["Strong 9", "Even 3", "Weak 1"]                    # strongest first, without the one you hardly met
    assert t.rating["Even 3"] == pytest.approx(900, abs=1)                       # your latest rating is the yardstick
    assert t.rating["Strong 9"] - 900 == pytest.approx(900 - t.rating["Weak 1"], abs=1)
    table = d.bot_rating_table()
    assert table["estimated rating"]["Even 3"] == "900" and table["your score"]["Even 3"] == "50%"
    assert table["estimated rating"]["Weak 1"].startswith("below ") and table["estimated rating"]["Strong 9"].startswith("above ")
    yardstick, left_out, accuracy = d.bot_rating_notes()
    assert "900 (Duolingo's own number)" in yardstick and "2 games" in left_out and "does not put them in this order" in accuracy
    same = against_bots(ci, [("Even", 3, even, 60.0), ("Weak", 1, enough, 50.0)])
    assert "much the same order" in same.bot_rating_notes()[-1]


def test_neighbouring_levels_are_put_together(ci):
    fewest = ci.load(TESTDATA).settings["rating"]["fewest_games_per_bot"]
    few, enough = [1] * (fewest - 1), [1, 0] * fewest
    d = against_bots(ci, [("Bot", 8, [1, 0], 50.0), ("Bot", 1, few, 50.0), ("Bot", 2, few, 50.0), ("Bot", 5, enough, 50.0), ("None", None, enough, 50.0)])
    t = d.bot_ratings
    assert dict(t.games) == {"Bot 1–2": 2 * len(few), "Bot 5–8": len(enough) + 2, "None": len(enough)}


def test_bots_need_a_yardstick(ci):
    fewest = ci.load(TESTDATA).settings["rating"]["fewest_games_per_bot"]
    d = against_bots(ci, [("Even", 3, [1, 0] * fewest, 50.0)], own=())
    assert d.own_rating is None and d.bot_rating_table().empty and "a rating of your own" in d.bot_rating_notes()[0]
    people = rated(ci, ["win", "loss"] * 5)                                      # no number from Duolingo: the estimate has to do
    people.shown = people.shown.iloc[:0]
    assert people.own_rating == (pytest.approx(900, abs=1), "the estimate from your results")


def test_own_rating_comes_from_the_downloads(ci, tmp_path):
    assert ci._shown_ratings(tmp_path / "missing").empty
    for stamp, content in (("20260102T030405Z", {"eloRating": 810}), ("20260101T000000Z", {"eloRating": 800}), ("20260103T000000Z", {})):
        (tmp_path / f"{stamp}.json").write_text(json.dumps(content), encoding="utf-8")
    assert list(ci._shown_ratings(tmp_path)) == [800, 810]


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


START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq -"


@pytest.mark.parametrize("epd, played, best, reply, more, cause, lost", [
    # The pawn on e5 attacks the knight already; a3 does nothing about it.
    ("4k3/8/8/4p3/3N4/8/P7/4K3 w - -", "a2a3", "d4f3", "e5d4", {}, "threat", 3),
    # The same, but the better move loses the knight too: something else made the move bad.
    ("4k3/8/8/4p3/3N4/8/P7/4K3 w - -", "a2a3", "a2a4", "e5d4", {}, "other", 0),
    ("4k3/8/2p5/8/8/2N5/8/4K3 w - -", "c3d5", "c3e4", "c6d5", {}, "onto", 3),                       # a free knight
    ("4k3/2p5/3p4/8/8/8/3R4/4K3 w - -", "d2d6", "d2d4", "c7d6", {}, "trade", 4),                    # a rook for a pawn
    ("3rk3/8/8/8/3N4/4B3/8/6K1 w - -", "e3g5", "g1f2", "d8d4", {}, "unguarded", 3),                 # the bishop guarded the knight
    ("4k3/8/8/b7/8/2P5/8/4R1K1 w - -", "c3c4", "g1f2", "a5e1", {}, "unguarded", 5),                 # the pawn stood in the way
    ("4k3/8/8/3n4/8/8/P7/R5K1 w - -", "g1h1", "a1c1", "d5c3", {}, "other", 0),                      # nothing in it for either side
    ("4k3/8/8/8/1n6/8/P5K1/R7 w - -", "g2f1", "a2a3", "b4c2", {}, "other", 0),                      # attacks one thing: it can move
    ("4k3/8/8/8/1n6/8/P6P/R6K w - -", "h1g1", "a2a3", "b4c2", {}, "other", 0),
    ("6k1/5ppp/8/8/8/8/5PPP/r3R1K1 b - -", "a1a2", "a1e1", "e1e8", {"reply_mate": 1}, "king", 100), # the rook left the pin
    ("6k1/5ppp/8/8/8/8/r4PPP/4R1K1 b - -", "a2b2", "g7g6", "e1e8", {"reply_mate": 1}, "threat", 100),
    ("7k/8/8/6K1/8/8/8/5Q2 w - -", "f1f7", "g5g6", None, {"mate": 3}, "draw", 0),                    # stalemate
    ("6k1/5ppp/8/8/8/8/8/K3R3 w - -", "a1b1", "e1e8", "g7g6", {"mate": 1}, "chance", 0),
    ("4k3/8/8/3r4/8/2N5/8/4K3 w - -", "e1e2", "c3d5", "d5d4", {}, "chance", 0),                     # a free rook, not taken
    (START, "a2a3", "e2e4", "d7d5", {}, "other", 0),
    (START, "a2a3", "e2e4", "d7d5", {"missed": True}, "chance", 0),
])
def test_why_a_move_was_costly(ci, epd, played, best, reply, more, cause, lost):
    import positions

    why = positions.why_costly(epd, played, best, reply, **more)
    assert (why.cause, why.lost) == (cause, lost)
    assert why.cause in positions.CAUSES


def test_a_fork_is_told_from_a_threat_that_was_there(ci):
    import positions

    # ...Nc2+ hits king and rook only once the king is on e1.
    assert positions.why_costly("4k3/8/8/8/3n4/8/P7/R2K4 w - -", "d1e1", "d1d2", "d4c2")[:2] == ("tactic", 5)
    # With the king there already, the fork is a threat, and moving a pawn overlooks it.
    why = positions.why_costly("4k3/8/8/8/3n4/8/P7/R3K3 w - -", "a2a3", "a1c1", "d4c2")
    assert why[:2] == ("threat", 5)
    # A rook on the second rank takes the knight: no fork.
    assert positions.why_costly("4k3/8/8/8/3n4/8/P5R1/R2K4 w - -", "d1e1", "d1d2", "d4c2").cause == "other"
    knight = why.reply
    assert positions.was_threatened("4k3/8/8/8/3n4/8/P7/R3K3 b - -", knight, 5)
    assert not positions.was_threatened("4k3/8/8/8/3n4/8/P7/3RK3 b - -", knight, 5)


def test_the_reply_is_a_third_arrow(ci):
    move = ci.load(TESTDATA).costly.query("cause == 'threat'").iloc[0]
    plain, shown = ci.diagram(move, 200), ci.diagram(move, 200, reply=True)
    assert ci.THREAT not in plain and ci.THREAT in shown
    board = ci.board_at(move.epd_before)
    board.push_uci(move.uci)
    assert move.lost > 0 and board.is_legal(move.reply)


def test_reasons_cover_every_costly_move(ci):
    d = ci.load(TESTDATA)
    t = d.reasons
    assert t.moves.sum() == len(d.costly) and t.share.sum() == pytest.approx(1)
    assert t.damage.sum() == pytest.approx(d.costly.points_lost.sum())
    assert t.damage.is_monotonic_decreasing and set(t.index) == set(ci.CAUSES)
    assert d.main_reason.name != "other" and d.main_reason.title in d.habit()
    assert set(t.against) == {"too few to say"}                                  # five games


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
