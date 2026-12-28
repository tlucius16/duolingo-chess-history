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
            "epd_before": epd, "san": "", "label": "good", "points_lost": 0}


def game(match_id="m1", date="2026-01-02", kind="bot", family="Neural v2", level="500", **more):
    return {"match_id": match_id, "sequence": 1, "date": date, "opponent_type": kind, "bot_family": family,
            "bot_level": level, "player_color": "white", "player_result": "win", "final_position": "not over",
            "end_condition": "resignation", "opening": "", "player_acpl": "", "player_accuracy": "", "opponent_accuracy": "",
            **{f"{side}_accuracy_{phase}": "" for side in ("player", "opponent") for phase in ("opening", "middlegame", "endgame")},
            "player_blunder": 0, **more}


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
        assert q.also_good == expected and q.solution == p.solution


# White: Kf6, Ra1; Black: Kh8. 1. Kf7 Kh7 2. Rh1#, and nothing else mates in two.
MATE_IN_2 = "7k/8/5K2/8/8/8/8/R7 w - -"


def test_mate_in_2_is_proved_against_every_defence():
    board = chess.Board(f"{MATE_IN_2} 0 1")
    keys = pz.forced_mates_in_2(board)
    assert keys and board.fen().startswith(MATE_IN_2)               # the board is left as it was
    for key, hardest in keys.items():
        after = chess.Board(board.fen())
        after.push_uci(key)
        assert chess.Move.from_uci(hardest) in after.legal_moves
        for reply in list(after.legal_moves):
            after.push(reply)
            assert pz.mating_moves(after)
            after.pop()
    assert pz.forced_mates_in_2(chess.Board()) == {}


def test_mate_in_2_puzzles_need_a_miss(tmp_path):
    missed, found = (move(MATE_IN_2, uci, "f6f7", ev=1000, mate=2) for uci in ("a1a2", "f6f7"))
    [p] = pz.keep_forced_mates(find(missed), tmp_path / "c.json")
    assert p.theme == pz.MATE_IN_2 and p.solution == "f6f7" and p.replies["f6f7"] == "h8h7"
    assert "Kf7 Kh7 2. Rh1#. In the game you played Ra2." in pz.puzzle_texts(p)[1]
    assert pz.keep_forced_mates(find(found), tmp_path / "c.json") == []


# After 1. e4 e5 2. Qh5 Nc6 the queen can go to e5, where the knight takes it.
QUEEN_OUT = "r1bqkbnr/pppp1ppp/2n5/4p2Q/4P3/8/PPPP1PPP/RNB1KBNR w KQkq -"
AFTER_QXE5 = "r1bqkbnr/pppp1ppp/2n5/4Q3/4P3/8/PPPP1PPP/RNB1KBNR b KQkq -"
HANGS_QUEEN = {**move(QUEEN_OUT, "h5e5", "f1c4", ply=5, ev=20, cpl=900), "points_lost": 0.4}
TAKES_QUEEN = move(AFTER_QXE5, "c6e5", "c6e5", ply=6, ev=-880, is_player="false")


def test_blunders_that_lose_something(tmp_path):
    [p] = find(HANGS_QUEEN, TAKES_QUEEN)
    assert p.theme == pz.BLUNDER
    assert find(HANGS_QUEEN, {**TAKES_QUEEN, "best_move": "d7d6"}) == []              # nothing is taken
    assert find({**HANGS_QUEEN, "eval_before_cp": -600}, TAKES_QUEEN) == []           # lost already
    assert find({**HANGS_QUEEN, "points_lost": 0.1}, TAKES_QUEEN) == []               # not serious enough

    def check(margin):
        engine = [sys.executable, str(FAKE_ENGINE), str(margin), "f1c4", "h5e5,c6e5"]
        return pz.keep_avoidable_blunders([p], engine, tmp_path / f"{margin}.json", log=lambda _: None)

    [q] = check(900)
    assert q.solution == "f1c4" and q.replies == {"h5e5": "c6e5"} and q.also_good == ()
    assert pz.puzzle_texts(q)[1] == ("Stockfish's choice (+4.0). In the game you played Qxe5+, "
                                     "which allowed Nxe5, taking the queen.")
    assert check(20) == []                                          # a closer look: not a blunder after all


# The centre fork trick: the knight takes on e4, and d5 wins the piece back.
FORK_TRICK = "r1bqkb1r/pppp1ppp/2n2n2/4p3/2B1P3/2N2N2/PPPP1PPP/R1BQK2R b KQkq -"
TRICK = ["c3e4", "d7d5", "c4d3", "d5e4", "d3e4"]


def test_what_follows_an_answer(tmp_path):
    engine = [sys.executable, str(FAKE_ENGINE), "50", ",".join([*TRICK, "f8d6", "e1g1"]), "c4d5", "cut"]
    found = pz.lines_after(engine, [(FORK_TRICK, "f6e4", True), (FOOLS_MATE, "d8h4", True)], tmp_path / "c.json", log=lambda _: None)
    # The complete line, not the one that was cut short; the score is for the side that made the move; nothing follows a mate.
    assert found == {(FORK_TRICK, "f6e4"): pz.Line(-400, tuple(TRICK))}


def test_a_line_ends_where_the_answer_has_shown_its_point():
    def line(moves, good=True, answer="e2e4"):
        return list(pz.readable_line(chess.Board(), answer, moves.split(), good))

    shuffle = "a7a6 a2a3 b7b6 b2b3 c7c6 c2c3"
    assert line(shuffle) == shuffle.split()[:4] and line("a7a6 a2a3") == ["a7a6", "a2a3"]
    # White loses the pawn on e4 at once, and takes the knight on c3 later.
    later = "g8f6 g1h3 f6e4 a2a3 e4c3 d2c3 a7a6 h2h3"
    assert line(later) == later.split()[:6]                                     # reads on until it has paid off
    assert line(later, good=False) == later.split()[:4]                         # a bad move: until something is lost
    assert line("g8f6 g1h3 f6e4 a2a3 a7a6 h2h3 b7b6") == ["g8f6", "g1h3", "f6e4", "a2a3"]     # it never pays off: the first quiet point


def test_lines_are_added_to_accepted_moves_and_the_one_played(tmp_path):
    [p] = find(HANGS_QUEEN, TAKES_QUEEN)
    engine = [sys.executable, str(FAKE_ENGINE), "50", "g8e7", "f8e7"]
    [q] = pz.add_lines([pz.replace(p, also_good=("g1f3",))], engine, tmp_path / "c.json", log=lambda _: None)
    assert q.lines == {uci: pz.Line(-400, ("g8e7",)) for uci in ("f1c4", "g1f3", "h5e5")}


def test_a_position_is_used_for_one_theme_only():
    seen = set()
    [p] = find(MISSED_MATE)
    assert pz.select([p], 1, seen) == [p] and pz.select([p], 1, seen) == []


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
    assert "Wrote 2 puzzles" in out and "Skipped 1 missed captures and any other" in out
    assert sorted(p.name for p in (data / "puzzles").iterdir()) == ["avoid-stalemate-01.pgn", "mate-in-1-01.pgn"]
