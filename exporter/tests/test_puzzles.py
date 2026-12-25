from __future__ import annotations

import csv
import io
import sys
from pathlib import Path

import chess
import chess.pgn
import pytest

import cli
from duochess import puzzles as pz
from duochess.settings import ConfigError

FAKE_ENGINE = Path(__file__).with_name("fake_engine.py")

FOOLS_MATE = "rnbqkbnr/pppp1ppp/8/4p3/6P1/5P2/PPPPP2P/RNBQKBNR b KQkq -"   # ...Qh4#
TWO_MATES = "7k/8/6K1/8/8/8/8/Q2R4 w - -"                                  # several mates
NEAR_STALEMATE = "7k/8/8/6K1/8/8/8/5Q2 w - -"                              # Qf7 is stalemate
HANGING_QUEEN = "4k3/8/8/3q4/4P3/8/8/4K3 w - -"                            # exd5


def move(epd, uci, best, *, match_id="m1", ply=1, ev=0, mate="", cpl=0, is_player="true"):
    return {"match_id": match_id, "ply": ply, "move_number": (ply + 1) // 2, "is_player": is_player, "uci": uci,
            "eval_before_cp": ev, "eval_after_cp": ev, "mate_before": mate, "cpl": cpl, "best_move": best,
            "epd_before": epd, "san": "", "judgement": ""}


def game(match_id="m1", date="2026-01-02", kind="bot", family="Neural v2", level="500", **more):
    return {"match_id": match_id, "sequence": 1, "date": date, "opponent_type": kind, "bot_family": family,
            "bot_level": level, "player_color": "white", "player_result": "win", "final_position": "not over",
            "end_condition": "resignation", "opening": "", "player_acpl": "", "player_blunders": 0, **more}


MISSED_MATE = move(FOOLS_MATE, "d7d6", "d8h4", ply=4, ev=-1000, mate=-1)
STALEMATED = move(NEAR_STALEMATE, "f1f7", "g5g6", ply=61, ev=1000, mate=3, cpl=1000)
MISSED_CAPTURE = move(HANGING_QUEEN, "e1e2", "e4d5", ply=21, ev=400, cpl=900)


def write_tables(data_dir: Path, moves, games) -> Path:
    (data_dir / "analysis").mkdir(parents=True, exist_ok=True)
    for name, rows in (("moves", moves), ("games", games)):
        with (data_dir / "analysis" / f"{name}.csv").open("w", encoding="utf-8", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    return data_dir


def as_text(row):
    return {k: str(v) for k, v in row.items()}


def find(*moves, games=None):
    return pz.find_candidates([as_text(m) for m in moves], games or [game()])


def parse(text):
    stream, parsed = io.StringIO(text), []
    while (g := chess.pgn.read_game(stream)) is not None:
        assert not g.errors
        parsed.append(g)
    return parsed


def comment(node):
    return " ".join(node.comments)


def test_themes_are_recognised():
    found = find(MISSED_MATE, STALEMATED, MISSED_CAPTURE)
    assert [(p.theme, p.solution) for p in found] == [
        (pz.MATE, "d8h4"), (pz.STALEMATE, "g5g6"), (pz.CAPTURE, "e4d5")]


@pytest.mark.parametrize("row", [
    {**MISSED_MATE, "uci": "d8h4"},                    # delivered the mate
    {**MISSED_MATE, "is_player": "false"},             # the opponent's miss
    {**MISSED_MATE, "mate_before": 1},                 # the table says White mates: not Black's chance
    {**STALEMATED, "eval_before_cp": 0, "mate_before": ""},   # was not winning
    {**MISSED_CAPTURE, "uci": "e4d5"},                 # captured
    {**MISSED_CAPTURE, "cpl": 150},                    # cost too little
])
def test_non_puzzles_are_ignored(row):
    assert find(row) == []


def test_mate_pgn_accepts_every_mate_and_explains_the_game_move():
    row = move(TWO_MATES, "g6f6", "d1d8", ev=1000, mate=1)
    [p] = find(row)
    assert p.also_mate and p.solution not in p.also_mate
    [g] = parse(pz.puzzle_to_pgn(p))
    assert g.headers["Orientation"] == "white" and g.headers["Result"] == "*"
    assert comment(g) == "White to play. Find the checkmate in one move."
    main, played, *others = g.variations
    assert main.board().is_checkmate() and played.move.uci() == "g6f6"
    assert not played.board().is_checkmate() and "not checkmate" in comment(played)
    assert others and all(v.board().is_checkmate() and "Correct" in comment(v) for v in others)
    # Together they cover every mating move, so no right answer is called wrong.
    assert {v.move.uci() for v in (main, *others)} == set(pz.mating_moves(g.board()))


def test_stalemate_pgn():
    [g] = parse(pz.puzzle_to_pgn(find(STALEMATED)[0]))
    assert g.variations[1].board().is_stalemate() and "stalemate" in comment(g.variations[1])
    assert not g.variations[0].board().is_stalemate()
    assert g.board().fullmove_number == 31
    assert "Other moves may win too" in comment(g)


def test_people_are_never_named():
    [p] = find(MISSED_MATE, games=[{**game(kind="pvp", family="", level=""), "opponent": "secret_name"}])
    text = pz.puzzle_to_pgn(p)
    assert '[White "Opponent"]' in text and '[Black "You"]' in text
    assert "secret_name" not in text and "m1" not in text


def test_select_limits_per_game_and_drops_repeats():
    two = move(TWO_MATES, "g6f6", "d1d8", ply=3, ev=1000, mate=1)
    rows = [two, MISSED_MATE, {**MISSED_MATE, "match_id": "m2"}]
    found = find(*rows, games=[game(), game("m2", date="2026-03-01")])
    # m2 is newer, so it keeps the shared position; m1 falls back to its other mate.
    assert [(p.match_id, p.epd) for p in pz.select(found, 1)] == [("m2", FOOLS_MATE), ("m1", TWO_MATES)]


@pytest.mark.parametrize("margin, kept", [(500, 1), (20, 0)])
def test_captures_need_a_clear_margin(tmp_path, margin, kept):
    data = write_tables(tmp_path, [MISSED_CAPTURE], [game()])
    report = pz.export_puzzles(data, engine=[sys.executable, str(FAKE_ENGINE), str(margin)], log=lambda _: None)
    assert (report.captures_found, report.captures_clear, report.counts[pz.CAPTURE]) == (1, kept, kept)
    if kept:
        [g] = parse(report.files[0].read_text(encoding="utf-8"))
        assert "takes the queen (+4.0; the next best move is -1.0)" in comment(g.variations[0])


def test_checks_are_cached(tmp_path, monkeypatch):
    engine, cache = [sys.executable, str(FAKE_ENGINE), "500"], tmp_path / "checks.json"
    first = pz.check_positions(engine, [HANGING_QUEEN], cache, log=lambda _: None)
    searched = []
    real = pz._search
    monkeypatch.setattr(pz, "_search", lambda c, epds, *rest: searched.extend(epds) or real(c, epds, *rest))
    assert pz.check_positions(engine, [HANGING_QUEEN], cache) == first
    assert searched == []


def test_other_winning_moves_are_found(tmp_path):
    [p] = find(STALEMATED)
    for margin, expected in ((10, ("f1f8", "f1e1")), (500, ("f1f8",))):
        engine = [sys.executable, str(FAKE_ENGINE), str(margin), "f1f8", "f1e1"]
        [q] = pz.add_winning_moves([p], engine, tmp_path / f"{margin}.json", log=lambda _: None)
        assert q.also_winning == expected and q.solution == p.solution


def test_engine_does_not_see_credentials():
    assert pz.engine_env({"PATH": "x", "DUOLINGO_JWT": "secret", "DUOLINGO_COOKIE": "secret"}) == {"PATH": "x"}


def test_files_are_split_and_leftovers_removed(tmp_path, monkeypatch):
    monkeypatch.setattr(pz, "CHAPTERS_PER_FILE", 1)
    found = find(MISSED_MATE, move(TWO_MATES, "g6f6", "d1d8", ply=9, ev=1000, mate=1))
    assert [p.name for p in pz.write_theme(tmp_path, pz.MATE, found)] == ["mate-in-1-01.pgn", "mate-in-1-02.pgn"]
    (tmp_path / "mate-in-1-mine.pgn").write_text("keep", encoding="utf-8")
    pz.write_theme(tmp_path, pz.MATE, found[:1])
    assert sorted(p.name for p in tmp_path.iterdir()) == ["mate-in-1-01.pgn", "mate-in-1-mine.pgn"]


def test_missing_or_old_tables(tmp_path):
    with pytest.raises(ConfigError, match="run the analysis first"):
        pz.export_puzzles(tmp_path, engine=None)
    write_tables(tmp_path, [{"match_id": "m1"}], [game()])
    with pytest.raises(ConfigError, match="rerun the analysis"):
        pz.export_puzzles(tmp_path, engine=None)


def test_cli_without_engine(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(cli, "load_dotenv", lambda path: [])
    data = write_tables(tmp_path, [MISSED_MATE, STALEMATED, MISSED_CAPTURE], [game()])
    assert cli.main(["--data-dir", str(data), "puzzles", "--no-engine"]) == 0
    out = capsys.readouterr().out
    assert "Wrote 2 puzzles" in out and "Skipped 1 missed captures" in out
    assert sorted(p.name for p in (data / "puzzles").iterdir()) == ["avoid-stalemate-01.pgn", "mate-in-1-01.pgn"]
