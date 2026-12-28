from __future__ import annotations

import json
import re
import sys

import chess
import pytest

from browser import run_in_browser
from duochess import page
from duochess import puzzles as pz
from duochess.settings import load_move_labels
from test_puzzles import FAKE_ENGINE, FORK_TRICK, TRICK
from test_puzzles import (
    FOOLS_MATE, HANGS_QUEEN, MATE_IN_2, MISSED_MATE, STALEMATED, TAKES_QUEEN, TWO_MATES, find, game, move, write_tables,
)

# The page wants whole games, so these single positions pose as one-move games.
ONE_MISSED_MATE = {**MISSED_MATE, "ply": 1}
MATE_CHOICE = move(TWO_MATES, "g6f6", "d1d8", match_id="m2", ev=1000, mate=1)

# 1. f3 e5 2. g4 d6 (missing Qh4#) 3. a3 Qh4#, evals from White's side.
SHORT_GAME = [
    # uci, san, eval before, eval after, mate before, label, best move
    ("f2f3", "f3", 30, -80, "", "book", "e2e4"),
    ("e7e5", "e5", -80, -70, "", "book", "e7e5"),
    ("g2g4", "g4", -70, -1000, "", "blunder", "g2g3"),
    ("d7d6", "d6", -1000, -150, -1, "miss", "d8h4"),
    ("a2a3", "a3", -150, -1000, "", "blunder", "d2d4"),
    ("d8h4", "Qh4#", -1000, -1000, -1, "best", "d8h4"),
]


def short_game_tables(data_dir, labels=None, **more):
    """The short game, with other labels for some plies if given."""
    moves, board = [], chess.Board()
    for ply, (uci, san, before, after, mate, label, best) in enumerate(SHORT_GAME, start=1):
        row = move(board.epd(), uci, best, ply=ply, ev=before, mate=mate, is_player=str(ply % 2 == 0).lower())
        moves.append({**row, "san": san, "eval_after_cp": after, "label": (labels or {}).get(ply, label)})
        board.push_uci(uci)
    assert board.is_checkmate()
    games = [game(player_color="black", final_position="checkmate", end_condition="checkmate",
                  opening="Barnes Opening", player_acpl=283.3, player_accuracy=61.8, opponent_accuracy=30.0,
                  player_accuracy_opening=61.8, **more)]
    return write_tables(data_dir, moves, games)

HELPERS = """
// Without chance the trainer takes the first puzzle in its queue. The page has already begun with a random one: begin again.
Math.random = () => 0;
const beginAgain = () => { Object.assign(session, { open: null, last: null, games: [], reviews: 0 }); dispatchEvent(new Event("hashchange")); };
beginAgain();
const board = () => document.querySelector(".board");
const square = (name) => board().querySelector(`[data-square=${name}]`);
const centre = (name) => { const r = square(name).getBoundingClientRect();
    return { clientX: r.x + r.width / 2, clientY: r.y + r.height / 2, bubbles: true, button: 0 }; };
const press = (name) => { square(name).dispatchEvent(new PointerEvent("pointerdown", centre(name)));
    square(name).dispatchEvent(new PointerEvent("pointerup", centre(name))); };
const play = (from, to) => { press(from); press(to); };
const text = () => [...document.querySelector(".feedback")?.childNodes ?? []].filter((node) => node.className !== "why").map((node) => node.textContent).join("");
const why = () => [...document.querySelectorAll(".why li")].map((node) => node.textContent);
const button = (label) => [...document.querySelectorAll("button")].find((b) => b.textContent === label);
const saved = () => JSON.parse(localStorage.getItem("duochess-trainer-v1"));
const key = (name) => document.dispatchEvent(new KeyboardEvent("keydown", { key: name, bubbles: true }));
const caption = () => document.querySelector(".review [aria-live]").textContent;
const arrows = () => [...document.querySelectorAll(".board > .arrows > *")].map((node) =>
    (node.firstChild ?? node).style.stroke.replace("var(--", "").replace(")", ""));
const bars = () => ({ win: document.querySelector(".win-text").textContent, number: document.querySelector(".eval-bar span").textContent,
    white: document.querySelector(".eval-bar .white").style.height, title: document.querySelector(".eval-bar").title,
    hidden: getComputedStyle(document.querySelector(".eval-bar")).visibility === "hidden" });
const draw = (from, to) => { square(from).dispatchEvent(new PointerEvent("pointerdown", { ...centre(from), button: 2 }));
    square(to).dispatchEvent(new PointerEvent("pointerup", { ...centre(to), button: 2 })); };
"""


def build(data_dir, change=lambda report: None):
    report = pz.collect_puzzles(data_dir, engine=None)
    change(report)
    return page.page_data(data_dir, report)


@pytest.fixture
def data(tmp_path):
    return build(write_tables(tmp_path / "data", [ONE_MISSED_MATE, MATE_CHOICE],
                              [game(), game("m2", date="2026-02-02", sequence=2)]))


def test_page_is_self_contained_and_data_is_escaped(data):
    data["puzzles"][0]["opponent"] = "</script><script>alert(1)</script>"
    text = page.render_page(data)
    assert "{{" not in text and "alert(1)</script>" not in text
    assert not re.search(r"""(src|href)=["']https?:""", text)
    embedded = re.search(r'id="data">(.*?)</script>', text, re.S)[1]
    assert json.loads(embedded) == json.loads(json.dumps(data))


def test_puzzles_are_newest_first_and_accept_every_mate(data):
    first, second = data["puzzles"]
    assert (first["date"], second["date"]) == ("2026-02-02", "2026-01-02")
    assert (first["game"], second["game"]) == (0, 1)
    assert len(first["accepted"]) > 1 and first["accepted"][0] == "d1d8"
    assert second["fen"].startswith(FOOLS_MATE)
    assert first["id"] != second["id"] and re.fullmatch("[0-9a-f]{12}", first["id"])


def test_trainer_in_a_browser(data, tmp_path):
    result = run_in_browser(page.render_page(data), HELPERS + """
        const log = {};
        log.start = document.getElementById("queue").textContent;
        play("g6", "f6");                                   // the move from the game: wrong
        log.wrong = text();
        play("d1", "d8");                                   // right, but not at the first try
        log.right = text();
        log.piece = square("d8").getAttribute("aria-label");
        button("Next puzzle").click();
        log.flipped = board().firstChild.dataset.square;    // Black to play: h1 is top left
        square("d8").click(); square("h4").click();         // keyboard presses arrive as plain clicks
        log.second = text();
        log.cards = Object.values(saved().cards).map((c) => [c.step, c.tries, c.right]);
        button("Next puzzle").click();
        log.done = text();
        log.today = document.getElementById("today").textContent;
        return log;
    """, tmp_path)
    assert result["start"] == "0 to review · 2 new"
    assert "Not Kf6" in result["wrong"] and "not checkmate. Try again" in result["wrong"]
    assert result["right"].startswith("Correct!") and result["piece"] == "d8, white rook"
    assert result["flipped"] == "h1" and result["second"].startswith("Correct!")
    assert result["cards"] == [[0, 1, 0], [1, 1, 1]]
    assert result["done"].startswith("All done for now") and "due in 10 min" in result["done"]
    assert result["today"] == "Today: 1 of 2 right at the first try. Streak: 1 day."


def test_puzzles_are_varied(data, tmp_path):
    result = run_in_browser(page.render_page(data), HELPERS + """
        const log = {}, now = Date.now(), day = 86400000;
        const puzzle = (id, game, ply) => ({ id, game, ply });
        // Two reviews, then a new one; the last puzzles' games wait, and only the front of the queue is drawn from.
        const due = Array.from({ length: 30 }, (_, i) => puzzle(`r${i}`, i, 1)), fresh = Array.from({ length: 30 }, (_, i) => puzzle(`n${i}`, i, 9));
        const from = (reviews, games, last, random, ...queues) => { Object.assign(session, { reviews, games, last }); return choosePuzzle(...queues, () => random)?.id; };
        log.chosen = [from(0, [], null, 0, due, fresh), from(0, [], null, 0.999, due, fresh), from(2, [], null, 0, due, fresh),
            from(2, [0, 1], null, 0, due, fresh), from(2, [], null, 0, due, []), from(0, [], null, 0, [], fresh)];
        log.scarce = [from(0, [0], "r0", 0, [due[0]], [fresh[0]]), from(0, [0], "r0", 0, [due[0]], []), from(0, [], null, 0, [], [])];

        const card = { step: 0, tries: 1, right: 0, due: now }, twins = [puzzle("later", 1, 12), puzzle("first", 1, 10), puzzle("far", 1, 16), puzzle("other", 2, 11)];
        const kept = (cards) => withoutTwins(twins, { cards }).map((p) => p.id);
        log.twins = [kept({}), kept({ later: card }), kept({ later: card, first: card })];

        const progress = { cards: {}, days: {} };
        log.standing = [standing(undefined, now)];
        recordAnswer(progress, "a", false, now - 3 * day);
        log.standing.push(standing(progress.cards.a, now));
        recordAnswer(progress, "a", true, now - 5 * 3600000);
        log.standing.push(standing(progress.cards.a, now));

        const shown = () => document.getElementById("standing").textContent, turn = () => document.querySelector("#view h2").textContent;
        log.new = shown();
        Math.random = () => 0.999;                          // the other puzzle comes first now
        beginAgain();
        log.other = turn();
        location.hash = "#games"; await wait(50);
        Math.random = () => 0;
        location.hash = "#train"; await wait(50);
        log.back = turn();                                  // not answered yet: still the same one
        const cards = Object.fromEntries(JSON.parse(document.getElementById("data").textContent).puzzles.map((p) => [p.id, { step: 1, tries: 3, right: 2, due: now }]));
        localStorage.setItem("duochess-trainer-v1", JSON.stringify({ cards, days: {} }));
        beginAgain();
        log.review = shown();
        return log;
    """, tmp_path)
    assert result["chosen"] == ["r0", "r9", "n0", "n2", "r0", "n0"]
    assert result["scarce"] == ["n0", "r0", None]             # rather a new one from the same game than the same puzzle again
    assert result["twins"] == [["first", "far", "other"], ["later", "far", "other"], ["later", "first", "far", "other"]]
    assert result["standing"] == [["New", ""], ["Review", " · missed 3 days ago"], ["Review", " · solved 5 hours ago · right 1 of 2 times"]]
    assert result["new"] == "New" and result["other"] == result["back"] == "Black to play"
    assert result["review"] == "Review · solved 18 hours ago · right 2 of 3 times"


def test_trainer_schedule_and_other_answers(tmp_path):
    def add_answer(report):
        [p] = report.puzzles[pz.STALEMATE]
        report.puzzles[pz.STALEMATE] = [pz.replace(p, also_good=("f1f6",))]

    data = build(write_tables(tmp_path / "data", [{**STALEMATED, "ply": 1}], [game()]), add_answer)
    result = run_in_browser(page.render_page(data), HELPERS + """
        const log = {}, noon = new Date(2026, 5, 15, 12).getTime(), day = 86400000;
        play("f1", "f7");
        log.stalemate = text();
        play("f1", "f6");
        log.other = text();
        const progress = { cards: {}, days: {} };
        log.gaps = [];
        for (let i = 0, now = noon; i < 7; i++) {
            recordAnswer(progress, "x", true, now);
            log.gaps.push((progress.cards.x.due - now) / day);
            now += day;
        }
        log.streak = [streak(progress, noon + 6 * day), streak(progress, noon + 7 * day), streak(progress, noon + 8 * day)];
        recordAnswer(progress, "x", false, noon);
        log.missed = [progress.cards.x.step, (progress.cards.x.due - noon) / 60000];

        // The table: solved after one first-try success, learned after four in a row; a miss undoes only "learned".
        const [{ id }] = JSON.parse(document.getElementById("data").textContent).puzzles;
        log.table = [];
        for (const [step, tries, right] of [[0, 1, 0], [1, 1, 1], [3, 3, 3], [4, 4, 4], [0, 5, 4]]) {
            localStorage.setItem("duochess-trainer-v1", JSON.stringify({ cards: { [id]: { step, tries, right, due: 1 } }, days: {} }));
            location.hash = "#games";
            await wait(50);
            location.hash = "#train";
            await wait(50);
            const row = [...document.querySelectorAll("#themes tbody tr")].find((r) => r.cells[0].textContent === "Avoid stalemate");
            log.table.push([...row.cells].slice(1).map((c) => c.textContent).join(" | "));
        }
        return log;
    """, tmp_path)
    assert "stalemate" in result["stalemate"]
    assert result["other"].startswith("Correct!Stockfish's choice was Kg6, but this wins too.")
    assert result["gaps"] == [0.75, 2.75, 6.75, 15.75, 34.75, 89.75, 89.75]
    assert result["streak"] == [7, 7, 0]
    assert result["missed"] == [0, 10]
    assert result["table"] == ["0% | 0 / 1 | 0 / 1", "100% | 1 / 1 | 0 / 1", "100% | 1 / 1 | 0 / 1", "100% | 1 / 1 | 1 / 1",
                               "80% | 1 / 1 | 0 / 1"]


EXPLAINED = [
    # What a capture is worth.
    ("4k3/8/8/3n4/8/2N5/8/4K3 w - - 0 30", "c3d5", ["It takes the knight for free: nothing can take back.", "That knight was attacking your knight on c3."]),
    ("4k3/8/4p3/3n4/8/2N5/8/3RK3 w - - 0 30", "c3d5", ["It takes the knight (3 points). Even if they take back, you are 1 point ahead."]),
    ("4q1k1/5ppp/4p3/3n4/8/8/4QPPP/3R2K1 w - - 0 30", "d1d5", ["It gives up a rook for a knight. If the pawn takes back, Qxe8# is checkmate."]),
    ("4q1k1/5pp1/4p2p/3n4/8/8/4QPPP/3R2K1 w - - 0 30", "d1d5", ["If the pawn takes back, Qxe8+ wins the queen."]),
    ("4k3/8/4p3/3p4/8/2N5/8/4K3 w - - 0 30", "c3d5", ["It gives up a knight for a pawn."]),
    ("rn1qkb1r/pp2pppp/2p2n2/3p4/3PP3/2N5/PPP2PPP/R1BQKB1R b KQkq - 0 5", "f6e4",
     ["It wins the pawn: if they take back, so do you, and that is an even trade."]),
    ("r5k1/5ppp/8/3b4/8/8/8/R2B2K1 w - - 0 30", "a1a8", ["It is a trade: you take the rook, and they can take back.", "There is only one legal answer."]),
    ("4k3/8/8/8/8/5n2/4p3/3R3K b - - 0 40", "e2d1n", ["It takes the rook for free: nothing can take back.", "The pawn becomes a knight."]),
    # Threats of the opponent, answered in different ways.
    ("4k3/8/8/6p1/7B/8/8/4K3 w - - 0 30", "h4g3", ["Your bishop on h4 was under attack from the pawn on g5. On g3 it is safe."]),
    ("4k3/8/8/6b1/8/4N3/8/3K4 w - - 0 30", "d1d2", ["It protects your knight on e3, which the bishop on g5 was attacking."]),
    ("4k3/8/7b/8/8/4P3/3R4/K7 w - - 0 30", "e3e4", ["Careful: your rook on d2 can still be taken."]),
    ("4k3/7b/8/8/8/4P3/2N5/K7 w - - 0 30", "e3e4", ["It blocks the way of the bishop on h7, which was attacking your knight on c2."]),
    ("4r1k1/5ppp/8/8/8/8/3R1PPP/6K1 w - - 0 30", "g2g3", ["It stops Re1#, which was threatened."]),
    # What the move attacks.
    ("r3k3/8/8/3N4/8/8/8/4K3 w - - 0 30", "d5c7", ["It gives check and attacks the rook on a8 at the same time: a fork."]),
    ("4k3/8/8/2r1r3/8/8/3P4/6K1 w - - 0 30", "d2d4", ["It attacks the rook on c5 and the rook on e5 at the same time: a fork."]),
    ("4k3/8/8/3q4/8/8/8/R3K3 w - - 0 30", "a1d1", ["It threatens to take the queen on d5, which nothing protects."]),
    ("4k3/8/2p5/3q4/8/8/8/R3K3 w - - 0 30", "a1d1", ["It threatens to take the queen on d5, which would win 4 points."]),
    ("6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 30", "a1b1", ["It threatens Rb8#, checkmate."]),
    ("4k3/4n3/8/8/8/8/8/R5K1 w - - 0 30", "a1e1", ["It pins the knight on e7: the king on e8 stands behind it."]),
    ("3qk3/8/8/8/8/3B4/8/3RK3 w - - 0 30", "d3b5", ["It gives check.", "It opens a line: your rook on d1 now threatens to take the queen on d8, which would win 4 points."]),
    # Quiet moves.
    ("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1", "g1f3", ["It brings the knight into the game.", "It controls d4 and e5 in the centre."]),
    ("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1", "e2e4", ["It opens a line for your queen and bishop.", "It controls d5 in the centre."]),
    ("4k3/8/8/8/8/8/8/4K2R w K - 0 30", "e1g1", ["Castling brings the king to safety and the rook into the game."]),
    ("4k3/8/8/1P6/8/8/8/4K3 w - - 0 40", "b5b6", ["No pawn can stop this one, and it has 2 steps to go."]),
    ("4k3/7p/8/8/8/8/7P/K7 w - - 0 40", "a1b1", ["It is a quiet move"]),
    ("4k3/7p/8/8/8/8/7P/K7 w - - 0 40", "a1b2", ["It brings the king closer to the middle"]),
    # Out of check, and what remains to be taken.
    ("4k3/8/8/8/8/8/3P4/r3K1N1 w - - 0 30", "e1e2", ["It moves the king out of check.", "Careful: your knight on g1 can still be taken."]),
    ("4k3/8/8/8/8/3B4/8/r3K3 w - - 0 30", "d3b1", ["It blocks the check.", "Careful: your bishop on b1 can still be taken."]),
    # Checkmate.
    ("6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 30", "a1a8", ["The rook on a8 gives check. Nothing can take it or step in between.",
                                                    "The king has no square: f8 and h8 are covered, and its own pieces stand on f7, g7 and h7."]),
    ("6k1/2Q5/5K2/8/8/8/8/8 w - - 0 60", "c7g7", ["The queen on g7 gives check, and the king cannot take it: the king on f6 protects it."]),
    ("6rk/6pp/8/6N1/8/8/8/6K1 w - - 0 30", "g5f7", ["The knight on f7 gives check, and nothing can take it.",
                                                   "The king has no square: its own pieces stand on g7, g8 and h7."]),
]


def test_moves_are_explained(data, tmp_path):
    asked = json.dumps([row[:2] for row in EXPLAINED])
    result = run_in_browser(page.render_page(data), f"return {asked}.map(([fen, uci]) => explainMove(fen, uci));", tmp_path)
    for (fen, uci, expected), found in zip(EXPLAINED, result, strict=True):
        text = " ".join(found["lines"])
        assert found["lines"] and all(part in text for part in expected), f"{fen} {uci}: {found['lines']}"
        assert len(found["lines"]) <= 5 and all(line.endswith(".") for line in found["lines"])
        board = chess.Board(fen)
        board.push_uci(uci)
        assert all(board.color_at(chess.parse_square(arrow[:2])) != board.turn for arrow in found["attacks"])      # from your pieces


def test_giving_something_up_is_explained_by_what_follows(data, tmp_path):
    knight = "4k3/8/4p3/3p4/8/2N5/8/4K3 w - - 0 30"
    cases = [
        (f"{FORK_TRICK} 5 4", "f6e4", TRICK, ["It gives up a knight for a pawn, but the moves below win it back.",
                                             "After Nxe4, d5 follows. It attacks the knight on e4 and the bishop on c4 at the same time: a fork."]),
        (knight, "c3d5", ["e6d5", "e1e2"], ["After the moves below you are still 2 points down, but Stockfish counts it among the good moves."]),
        ("6k1/5ppp/4p3/3p4/8/8/3Q1PPP/3RR1K1 w - - 0 30", "d2d5", ["e6d5", "e1e8"], ["It gives up a queen for a pawn. If the pawn takes back, Re8# is checkmate."]),
        # A quiet move that prepares something.
        ("4k3/7p/8/8/8/2r5/7P/K7 w - - 0 40", "a1b1", ["c3c8", "b1b2"], ["It is a quiet move: it takes nothing and threatens nothing at once."]),
        ("4k3/8/8/8/8/2r5/7P/K7 w - - 0 40", "a1b1", ["c3c2", "b1c2"], ["But the moves below win 5 points.", "After Rc2, Kxc2 follows. It takes the rook for free"]),
    ]
    for fen, uci, following, _ in cases:
        board = chess.Board(fen)
        for step in (uci, *following):
            board.push_uci(step)
    found = run_in_browser(page.render_page(data), f"""
        return {json.dumps(cases)}.map(([fen, uci, next]) => explainMove(fen, uci, next).lines.join(" "));
    """, tmp_path)
    for (_, uci, _, expected), text in zip(cases, found, strict=True):
        assert all(part in text for part in expected), f"{uci}: {text}"


def test_what_follows_can_be_played_through(data, tmp_path):
    data["puzzles"] = [{**data["puzzles"][0], "theme": "avoid-blunder", "fen": f"{FORK_TRICK} 5 4", "played": "a7a6", "solution": "f8c5",
                        "accepted": ["f8c5", "f6e4"], "replies": {}, "value": {"cp": 10, "mate": None}, "lines": {
                            "f8c5": {"cp": 10, "mate": None, "moves": "d2d3 d7d6"},
                            "f6e4": {"cp": -30, "mate": None, "moves": " ".join(TRICK)},
                            "a7a6": {"cp": -1000, "mate": -2, "moves": "f3g5 a6a5 c4f7 e8e7 c3d5"}}}]
    data["themes"]["avoid-blunder"] = "Avoid the blunder"
    result = run_in_browser(page.render_page(data), HELPERS + """
        const log = {}, line = () => document.getElementById("line").textContent, follow = () => [...document.querySelectorAll(".follow")];
        button("Skip").click();
        play("f6", "e4");
        log.follow = follow().map((p) => p.textContent);
        log.first = [line(), bars().title];
        [...follow()[0].querySelectorAll("button")].find((b) => b.textContent === "d5").click();
        log.clicked = line();
        button("Next move").click();
        key("ArrowRight");
        log.stepped = line();
        key("ArrowRight"); key("ArrowRight");
        log.end = [line(), Boolean(button("Next move"))];
        play("f8", "e7");                                       // a move of your own leaves the line
        log.left = line();
        button("Your move: a6").click();
        key("ArrowRight"); key("ArrowRight");
        log.played = line();
        return log;
    """, tmp_path)
    assert result["follow"] == [
        "What follows: 5. Nxe4 d5 6. Bd3 dxe4 7. Bxe4. By then neither side has won anything (Stockfish: −0.3).",
        "After a6 in the game: 5. Ng5 a5 6. Bxf7+ Ke7 7. Nd5+. By then you have lost 1 point (Stockfish: you get mated in 2)."]
    assert result["first"] == ["4… Nxe4 · −0.3", "Evaluation from your side: −0.3"]
    assert result["clicked"] == "4… Nxe4 5. Nxe4 d5 · −0.3" and result["stepped"] == "4… Nxe4 5. Nxe4 d5 6. Bd3 dxe4 · −0.3"
    assert result["end"] == ["4… Nxe4 5. Nxe4 d5 6. Bd3 dxe4 7. Bxe4 · −0.3", False]
    assert result["left"].endswith("7. Bxe4 Be7 · not analysed")
    assert result["played"] == "4… a6 5. Ng5 a5 · you get mated in 1"


def test_what_follows_in_the_game_review(tmp_path):
    data = build(short_game_tables(tmp_path / "data"))
    [g] = data["games"]
    g["best"][3] = "b8c6"                                           # 2... Nc6, as if it were better than 2... d6
    board, positions = chess.Board(), []
    for uci in g["uci"]:
        positions.append(board.epd())
        board.push_uci(uci)
    engine, ids = [sys.executable, str(FAKE_ENGINE), "50", "e2e4,g8f6,b1c3", "e2e3"], [label["id"] for label in data["labels"]]
    for label, lines in (("book", {}), ("excellent", {4: "e2e4 g8f6 b1c3"})):       # only your own moves
        g["labels"][3] = ids.index(label)
        page.add_game_lines([g], [positions], engine, tmp_path / "lines.json")
        assert g["lines"] == lines
    result = run_in_browser(page.render_page(data), HELPERS + """
        const log = {}, follow = () => document.querySelector(".follow");
        location.hash = "#games/0/4";
        await wait(50);
        log.follow = follow().textContent;
        [...follow().querySelectorAll("button")].find((b) => b.textContent === "e4").click();
        log.clicked = caption();
        button("Next move").click();
        key("ArrowRight"); key("ArrowRight");
        log.end = [caption(), Boolean(button("Next move"))];
        key("Escape");
        log.back = caption();
        return log;
    """, tmp_path)
    assert result["follow"] == "What follows: 3. e4 Nf6 4. Nc3. By then neither side has won anything."
    assert result["clicked"].startswith("Trying out2… Nc6 3. e4 ·") and result["end"][0].startswith("Trying out2… Nc6 3. e4 Nf6 4. Nc3 ·")
    assert result["end"][1] is False and result["back"].startswith("2… d6")


def test_mate_in_2_in_a_browser(tmp_path):
    row = move(MATE_IN_2, "a1a2", "f6f7", ev=1000, mate=2)
    data = build(write_tables(tmp_path / "data", [row], [game()]))
    result = run_in_browser(page.render_page(data), HELPERS + """
        const log = {};
        play("a1", "a2");
        log.wrong = text();
        play("f6", "f7");
        log.first = text();
        log.reply = square("h7").getAttribute("aria-label");
        play("a1", "a2");
        log.second = text();
        play("a1", "h1");
        log.done = text();
        log.why = [why(), arrows(), document.getElementById("arrows").textContent];
        log.cards = Object.values(saved().cards).map((c) => [c.step, c.tries, c.right]);
        localStorage.clear();
        location.hash = "#games";
        await wait(50);
        location.hash = "#train";
        await wait(50);
        button("Show the answer").click();
        log.answer = text();
        log.mate = square("h1").getAttribute("aria-label");
        return log;
    """, tmp_path)
    assert "You played this in the game, but it does not force mate in two. Try again" in result["wrong"]
    assert result["first"] == "Kf7 is rightThe opponent answers Kh7. Now finish it."
    assert result["reply"] == "h7, black king" and "Not Ra2That is not checkmate." in result["second"]
    assert result["done"] == "Correct!Checkmate in two. In the game you played Ra2."
    lines, shown, meaning = result["why"]
    assert lines == ["Kf7 leaves only one legal move, and it allows checkmate.",
                     "The rook on h1 gives check. Nothing can take it or step in between.",
                     "The king has no square: g6, g7, g8, h6 and h8 are covered."]
    assert (shown, meaning) == (["attack"], "Orange: what Rh1# attacks")
    assert result["cards"] == [[0, 1, 0]]                           # missed at the first try, counted once
    assert result["answer"] == "The answer1. Kf7 Kh7 2. Rh1#. In the game you played Ra2."
    assert result["mate"] == "h1, white rook"


def test_blunder_puzzle_in_a_browser(tmp_path):
    def as_blunder(report):
        [p] = find({**HANGS_QUEEN, "ply": "1"}, {**TAKES_QUEEN, "ply": "2"})
        report.puzzles[pz.BLUNDER] = [pz.replace(
            p, solution="f1c4", also_good=("g1f3",), replies={"h5e5": "c6e5", "h5f7": "e8f7", "h5h7": "h8h7"},
            check=pz.Check("f1c4", 20, None))]

    rows = [{**HANGS_QUEEN, "ply": 1}, {**TAKES_QUEEN, "ply": 2}]
    data = build(write_tables(tmp_path / "data", rows, [game()]), as_blunder)
    result = run_in_browser(page.render_page(data), HELPERS + """
        const log = {}, today = () => document.getElementById("today").textContent;
        log.asked = [text(), arrows()];
        press("f1");                                            // no move yet: this only picks the bishop
        log.picked = text();
        press("e5");
        log.theirs = text();
        button("Nothing is in danger").click();
        log.found = [text(), arrows(), today(), saved().days];
        play("h5", "e5");
        log.played = text();
        play("h5", "f7");
        log.other = text();
        button("See it on the board").click();
        log.shown = [text(), arrows(), square("f7").getAttribute("aria-label")];
        button("Try again").click();
        play("g1", "f3");
        log.safe = text();
        const line = () => document.getElementById("line").textContent;
        log.other_safe = line();                                // accepted, but only the solution was evaluated
        log.why = why();
        log.threat = [arrows(), document.getElementById("arrows").textContent];
        button("Take back").click();
        log.before = [arrows(), document.getElementById("arrows").textContent];
        button("The answer").click();
        log.answer = [line(), bars().number];
        return log;
    """, tmp_path)
    assert result["asked"][0].startswith("First: what is the threat?Click the piece you would lose") and result["asked"][1] == []
    assert result["picked"].startswith("Nobody can win your bishop on f1.") and result["theirs"].startswith("Click one of your own pieces.")
    assert result["found"][0] == "Right, nothing is in danger yetNow find a safe move." and result["found"][1] == []
    assert "Threats spotted: 0 of 1." in result["found"][2]                          # the first answer counts
    assert list(result["found"][3].values()) == [{"tries": 0, "right": 0, "seen": 1, "spotted": 0}]
    assert result["played"] == ("Not Qxe5+You played this in the game. "
                                "The opponent answers Nxe5, taking the queen. Try again.")
    assert result["other"] == "Not Qxf7+The opponent answers Kxf7, taking the queen. Try again."
    assert result["shown"] == ["After Qxf7+The opponent answers Kxf7, taking the queen.", ["bad"], "f7, white queen"]
    assert result["why"][0] == "It threatens to take the pawn on e5." and "2 of the 39 possible moves here are safe." in result["why"][-1]
    assert result["threat"] == [["attack"], "Orange: what Nf3 attacks"] and result["before"] == [["accent"], "Blue: Stockfish's choice"]
    assert result["other_safe"].endswith("Nf3 · not analysed")
    assert result["answer"][0].endswith("Bc4 · +0.2") and result["answer"][1] == "0.2"
    assert result["safe"] == "Correct!That is safe. Stockfish's choice was Bc4. In the game you played Qxe5+."


def test_progress_can_be_saved_and_loaded(data, tmp_path):
    result = run_in_browser(page.render_page(data), HELPERS + """
        // Reading a real file takes real time, which the browser's simulated clock does not wait for:
        // the contents are handed over directly.
        const log = {}, written = [];
        let content;
        window.Blob = class extends Blob { constructor(parts, type) { super(parts, type); written.push(parts.join("")); } };
        Blob.prototype.text = File.prototype.text = async () => content;
        URL.createObjectURL = () => "blob:test";
        HTMLAnchorElement.prototype.click = function () { log.name = this.download; };
        const load = async (text) => {
            content = text;
            const transfer = new DataTransfer();
            transfer.items.add(new File([content], "progress.json"));
            const input = document.querySelector("input[type=file]");
            input.files = transfer.files;
            document.getElementById("backup").textContent = "";
            input.dispatchEvent(new Event("change"));
            await wait(0);
            return document.getElementById("backup").textContent;
        };
        play("d1", "d8");
        const before = JSON.stringify(saved());
        button("Save progress").click();
        const [backup] = written;

        localStorage.clear();                               // another browser: nothing there yet
        location.hash = "#games";
        await wait(50);
        location.hash = "#train";
        await wait(50);
        log.empty = document.getElementById("queue").textContent;
        log.loaded = await load(backup);
        log.restored = JSON.stringify(saved()) === before;
        log.queue = document.getElementById("queue").textContent;
        log.again = await load(backup);
        log.bad = [await load("hello"), await load("{}")];

        const [id] = Object.keys(saved().cards);
        const card = { step: 0, tries: 5, right: 1, due: 1 };
        log.cleaned = parseProgress(JSON.stringify({ app: "duochess-trainer-v1", days: { "x": card, "2026-01-01": { tries: 2, right: 1 } },
            cards: { [id]: card, "<b>": card, "aaaaaaaaaaaa": { ...card, step: 99 }, "bbbbbbbbbbbb": null } }));
        const mine = { cards: { [id]: { ...card, tries: 6 } }, days: {}, plays: {} };
        log.kept = [mergeProgress(mine, log.cleaned), mine.cards[id].tries];
        const place = "4k3/8/8/8/8/8/8/R3K3 w Q -", play1 = { tries: 1, right: 0 }, play2 = { tries: 2, right: 1 };
        const file = parseProgress(JSON.stringify({ app: "duochess-trainer-v1", cards: {}, days: {}, plays: { [place]: play2, "<b>": play2 } }));
        const old = { cards: {}, days: {}, plays: { [place]: play1 } };
        mergeProgress(old, file);
        localStorage.setItem("duochess-trainer-v1", '{"cards":{},"days":{}}');        // saved before positions could be played
        log.plays = [old.plays, loadProgress().plays];
        log.cleaned = [Object.keys(log.cleaned.cards).length, Object.keys(log.cleaned.days)];
        return log;
    """, tmp_path)
    assert re.fullmatch(r"chess-progress-\d{4}-\d\d-\d\d\.json", result["name"])
    assert result["empty"] == "0 to review · 2 new" and result["queue"] == "0 to review · 1 new"
    assert result["loaded"] == "Loaded: 1 puzzle updated." and result["restored"]
    assert result["again"] == "Loaded: 0 puzzles updated."
    assert result["bad"] == ["That is not a saved progress file."] * 2
    assert result["cleaned"] == [1, ["2026-01-01"]] and result["kept"] == [0, 6]     # more tries here: kept
    assert result["plays"] == [{"4k3/8/8/8/8/8/8/R3K3 w Q -": {"tries": 2, "right": 1}}, {}]


def test_value_of_a_solution():
    [p] = find(MISSED_MATE)
    value = lambda cp: page.puzzle_data(pz.replace(p, check=pz.Check(p.solution, cp, None)))["value"]
    assert page.puzzle_data(p)["value"] is None                                  # a mate in one needs no check
    assert value(120) == {"cp": 120, "mate": None}
    assert value(pz.MATE_SCORE - 3) == {"cp": 1000, "mate": 2}                   # the solution is the first of the three
    assert value(3 - pz.MATE_SCORE) == {"cp": -1000, "mate": -3}


def test_promotion_asks_for_a_piece(tmp_path):
    epd = "7k/4P3/6K1/8/8/8/8/8 w - -"          # e8=Q# and e8=R#
    row = move(epd, "g6f6", "e7e8q", ev=1000, mate=1)
    data = build(write_tables(tmp_path / "data", [row], [game()]))
    result = run_in_browser(page.render_page(data), HELPERS + """
        play("e7", "e8");
        const choices = [...document.querySelectorAll(".promote button")].map((b) => b.getAttribute("aria-label"));
        document.querySelector(".promote [aria-label=rook]").click();
        return { choices, text: text() };
    """, tmp_path)
    assert result["choices"] == ["queen", "rook", "bishop", "knight"]
    assert result["text"].startswith("Correct!Checkmate!")


def test_game_data(tmp_path):
    [g] = build(short_game_tables(tmp_path))["games"]
    assert g["evals"] == [30, -80, -70, -1000, -150, -1000, -1000] and g["mate"] == {3: -1, 5: -1}
    assert (g["color"], g["acpl"], g["over"]) == ("b", 283, "checkmate")
    assert g["accuracy"] == [61.8, 30.0] and g["phases"] == [[61.8, None], [None, None], [None, None]]
    names = [label["id"] for label in load_move_labels()["labels"]]
    assert [names[i] for i in g["labels"]] == ["book", "book", "blunder", "miss", "blunder", "best"]


def test_every_label_has_a_name_a_symbol_and_a_rule():
    rules = load_move_labels()
    labels = rules["labels"]
    assert all(label["title"] and label["about"] and label["group"] in ("strong", "solid", "weak", "costly") for label in labels)
    assert len({label["symbol"] for label in labels}) == len(labels) == 12
    assert {label["id"] for label in labels} == {r["id"] for r in rules["ratings"]} | set(rules["special"]) | {"best"}


def test_games_with_missing_moves_are_refused(tmp_path):
    with pytest.raises(ValueError, match="rerun the analysis"):
        build(write_tables(tmp_path, [MISSED_MATE], [game()]))      # starts at move 4


def test_review_in_a_browser(tmp_path):
    result = run_in_browser(page.render_page(build(short_game_tables(tmp_path / "data"))), HELPERS + """
        const log = {};
        play("d8", "h4");                                       // solve the puzzle, then follow it into the game
        [...document.querySelectorAll("a")].find((a) => a.textContent === "See it in the game").click();
        await wait(50);
        log.title = document.querySelector("h2").textContent;
        log.miss = caption();
        log.summary = [...document.querySelectorAll(".summary tbody tr")].map((r) => [...r.cells].map((c) => c.textContent).join(" "));
        log.moves = [...document.querySelectorAll(".moves button")].map((b) => b.title);
        log.arrows = arrows();
        log.accuracy = document.getElementById("accuracy").textContent;
        log.costly = [...document.querySelectorAll(".review .btn.small")].map((b) => b.textContent);
        log.marks = document.querySelectorAll(".graph .mark").length;
        key("ArrowRight");
        log.next = caption();
        key("End");
        log.end = caption();
        log.piece = square("h4").getAttribute("aria-label");
        log.hash = location.hash;
        key("Home");
        log.start = caption();
        location.hash = "#games";
        await wait(50);
        const cells = (row) => [...row.cells].map((c) => c.textContent);
        log.head = cells(document.querySelector(".scroll thead tr"));
        log.rows = [...document.querySelectorAll(".scroll tbody tr")].map(cells);
        log.totals = cells(document.querySelector(".scroll .totals"));
        const search = document.querySelector("input");
        search.value = "sicilian";
        search.dispatchEvent(new Event("input"));
        log.filtered = document.querySelectorAll("tbody tr").length;
        log.noTotals = cells(document.querySelector(".scroll .totals"));
        key("End");                                             // the closed game no longer listens
        log.after = location.hash;
        return log;
    """, tmp_path)
    assert result["title"] == "Won as Black against Neural v2 500"
    assert result["miss"].startswith("2… d6 · +1.5")
    assert ("Your move: Miss, from you mate in 1 to +1.5. Stockfish preferred Qh4# (blue arrow). "
            "The best reply is d4 (red arrow), but your opponent missed it.") in result["miss"]
    assert result["arrows"] == ["accent", "bad"] and result["costly"] == ["2… d6×", "Find better moves"] and result["marks"] == 1
    assert result["accuracy"] == "Accuracy: you 61.8%, opponent 30.0%"
    assert "3. a3 · you mate in 1" in result["next"] and "Their move: Blunder" in result["next"]
    assert result["next"].endswith("The best reply is Qh4# (red arrow).")            # and that is what you played
    assert "Qh4# · checkmate" in result["end"] and result["piece"] == "h4, black queen"
    assert "Your move: Best. Stockfish's first choice" in result["end"]
    assert result["moves"] == ["Book", "Book", "Blunder", "Miss", "Blunder", "Best"]
    assert {"★Best 1 0", "≡Book 1 1", "×Miss 1 0", "??Blunder 0 2", "!!Brilliant 0 0"} <= set(result["summary"])
    assert result["hash"] == "#games/0/6" and result["start"].startswith("Start of the game · −0.3")
    titles = [label["symbol"] + label["title"] for label in load_move_labels()["labels"]]
    assert result["head"] == ["Date", "Result", "You", "Opponent", "Opening", "Accuracy", "Avg. loss", *titles]
    counts = ["1" if title in ("★Best", "≡Book", "×Miss") else "0" for title in titles]
    assert result["rows"] == [["2026-01-02", "Won", "Black", "Neural v2 500", "Barnes Opening", "61.8%", "283", *counts]]
    assert result["totals"][-len(counts):] == counts and result["noTotals"][-len(counts):] == ["0"] * len(counts)
    assert result["filtered"] == 0 and result["after"] == "#games"


def test_good_moves_come_with_stockfishs_choice(tmp_path):
    tables = short_game_tables(tmp_path / "data", labels={1: "excellent", 2: "tricky", 3: "forced", 4: "great"})
    result = run_in_browser(page.render_page(build(tables)), HELPERS + """
        location.hash = "#games/0/0";
        await wait(50);
        const log = { start: arrows(), startBars: bars() };
        for (const name of ["excellent", "tricky", "forced", "great"]) { key("ArrowRight"); log[name] = [caption(), arrows()]; }
        return log;
    """, tmp_path)
    text, arrows = result["excellent"]
    assert text == ("1. f3 · +0.8✓ Their move: Excellent. Nearly as good as the best move. "
                    "Stockfish preferred e4 (blue arrow).")
    assert arrows == ["accent"]
    assert result["start"] == [] and "arrow" not in result["tricky"][0]                 # it was Stockfish's choice
    assert result["forced"][1] == result["great"][1] == [] and "Stockfish" not in result["forced"][0]


def test_bars_show_the_evaluation_and_the_chance_to_win(tmp_path):
    result = run_in_browser(page.render_page(build(short_game_tables(tmp_path / "data"))), HELPERS + """
        location.hash = "#games/0/0";
        await wait(50);
        const log = [bars()];
        for (let i = 0; i < 6; i++) { key("ArrowRight"); log.push(bars()); }
        key("f");
        log.push(bars(), document.querySelector(".eval-bar").classList.contains("flipped"), board().firstChild.dataset.square);
        return log;
    """, tmp_path)
    start, f3, e5, g4, d6, a3, mate, turned, upside_down, corner = result
    # +0.3 for White; you are Black: 100 / (1 + exp(0.00368208 * 30)) = 47.2 %
    assert start["win"] == "You 47%Chance to winOpponent 53%" and (start["number"], start["white"]) == ("0.3", "53%")
    assert start["title"] == "Evaluation from your side: −0.3"
    assert f3["win"].startswith("You 57%") and (f3["number"], f3["white"]) == ("0.8", "42%")
    assert g4["win"].startswith("You 98%") and (g4["number"], g4["white"]) == ("M1", "0%")          # mate in one for Black
    assert g4["title"] == "Evaluation from your side: you mate in 1"
    assert (mate["win"], mate["number"], mate["white"]) == ("You 100%Chance to winOpponent 0%", "#", "0%")
    assert turned == mate and not upside_down and corner == "a8" and not start["hidden"]            # Black was below before


def test_moves_can_be_tried_out_in_a_game(tmp_path):
    result = run_in_browser(page.render_page(build(short_game_tables(tmp_path / "data"))), HELPERS + """
        location.hash = "#games/0/3";
        await wait(50);
        const log = {}, link = (san) => [...document.querySelectorAll(".link")].find((b) => b.textContent === san);
        play("g8", "f6");
        log.other = [caption(), bars().win, arrows(), location.hash];
        play("b1", "c3");
        log.both = caption();
        button("Take back").click();
        key("ArrowLeft");
        log.takenBack = caption();
        play("d7", "d6");                                       // the move of the game: no line, the game goes on
        log.game = [caption(), location.hash];
        link("Qh4#").click();
        log.better = [caption(), bars().number, square("h4").getAttribute("aria-label")];
        key("Escape");
        log.escaped = [caption(), location.hash];
        link("d4").click();
        log.reply = [caption(), bars().number];                 // worth as much as the position it was the best move in
        button("Back to the game").click();
        log.home = location.hash;
        return log;
    """, tmp_path)
    text, win, arrows, where = result["other"]
    assert text.startswith("Trying out2… Nf6 · not analysedStockfish's choice here was Qh4#.")
    assert win == "You Chance to win: this position was not analysedOpponent " and arrows == [] and where == "#games/0/3"
    assert result["both"].startswith("Trying out2… Nf6 3. Nc3 · not analysed")
    assert result["takenBack"].startswith("2. g4 · you mate in 1")
    assert result["game"][0].startswith("2… d6 · +1.5") and result["game"][1] == "#games/0/4"
    text, number, piece = result["better"]
    assert text.startswith("Trying out2… Qh4# · checkmateQh4# is Stockfish's choice here.") and number == "#"
    assert piece == "h4, black queen" and result["escaped"] == [result["game"][0], "#games/0/4"]
    assert result["reply"][0].startswith("Trying out3. d4 · +1.5") and result["reply"][1] == "1.5"
    assert result["home"] == "#games/0/4"


def test_finding_better_moves_in_a_game(tmp_path):
    result = run_in_browser(page.render_page(build(short_game_tables(tmp_path / "data", labels={2: "mistake"}))), HELPERS + """
        location.hash = "#games/0/0";
        await wait(50);
        const log = {};
        button("Find better moves").click();
        log.first = [caption(), arrows(), bars().hidden];
        play("e7", "e5");
        log.played = caption();
        button("Next one").click();
        log.second = caption();
        play("g8", "f6");
        log.wrong = caption();
        button("Take back").click();
        log.again = caption();
        play("d8", "h4");
        log.right = caption();
        button("Done").click();
        log.done = [caption(), location.hash];
        button("Find better moves").click();
        button("Show the answer").click();
        log.shown = caption();
        return log;
    """, tmp_path)
    text, arrows, hidden = result["first"]
    assert text.startswith("Find a better move than 1… e5Black to play. Move 1 of 2 to improve.") and arrows == [] and hidden
    assert result["played"].startswith("e5 is Stockfish's choice")          # (the sample's label says otherwise)
    assert result["second"] == result["again"] and "Move 2 of 2" in result["second"] and "Next one" not in result["second"]
    assert result["wrong"].startswith("Nf6 is not Stockfish's choiceTake it back and try again.")
    assert result["right"].startswith("Qh4# is Stockfish's choiceIn the game you played d6, from you mate in 1 to +1.5.")
    assert result["done"][0].startswith("2… d6") and result["done"][1] == "#games/0/4"
    assert result["shown"].startswith("e5 is Stockfish's choice")


def test_arrows_can_be_drawn_on_the_board(tmp_path):
    result = run_in_browser(page.render_page(build(short_game_tables(tmp_path / "data"))), HELPERS + """
        location.hash = "#games/0/0";
        await wait(50);
        const log = {};
        draw("g1", "f3");
        draw("e4", "e4");
        log.two = arrows();
        draw("g1", "f3");                                       // the same again takes it away
        log.one = arrows();
        key("f");
        log.turned = arrows();
        press("a5");                                            // a click clears them
        log.none = arrows();
        draw("g1", "f3");
        key("ArrowRight");
        log.next = arrows();
        const menu = new MouseEvent("contextmenu", { bubbles: true, cancelable: true });
        square("e4").dispatchEvent(menu);
        log.menu = menu.defaultPrevented;
        return log;
    """, tmp_path)
    assert result == {"two": ["draw", "draw"], "one": ["draw"], "turned": ["draw"], "none": [], "next": [], "menu": True}


def test_spotting_the_threat_before_the_move(data, tmp_path):
    """Two positions: a pawn attacks the knight, and a back rank that is open to a mate."""
    first = data["puzzles"][0]
    data["puzzles"] = [
        {**first, "id": f"{i:012x}", "theme": "avoid-blunder", "fen": fen, "solution": best, "accepted": [best], "played": "a2a3", "replies": {},
         "ply": 10 * i}
        for i, (fen, best) in enumerate([("4k3/8/8/4p3/3N4/8/P7/4K3 w - - 0 30", "d4f3"), ("4r1k1/5ppp/8/8/8/8/P2R1PPP/6K1 w - - 0 30", "g2g3")])]
    data["themes"]["avoid-blunder"] = "Avoid the blunder"
    result = run_in_browser(page.render_page(data), HELPERS + """
        const log = {};
        button("Nothing is in danger").click();
        log.wrong = text();
        square("d4").click();                                   // from the keyboard
        log.right = [text(), arrows()];
        play("d4", "f3");
        log.solved = text();
        button("Next puzzle").click();
        press("d2");
        log.rook = text();
        button("Show me").click();
        log.shown = [text(), arrows()];
        log.days = Object.values(saved().days);
        document.querySelector("input[type=checkbox]").click();
        button("Show the answer").click();
        location.hash = "#games";
        await wait(50);
        localStorage.removeItem("duochess-trainer-v1");
        location.hash = "#train";
        await wait(50);
        log.off = [document.querySelector(".feedback"), document.querySelector("input[type=checkbox]").checked];
        return log;
    """, tmp_path)
    assert result["wrong"].startswith("Something is in danger.")
    assert result["right"] == ["Well spottedThe pawn on e5 attacks your knight on d4. Now find a safe move.", ["bad"]]
    assert result["solved"].startswith("Correct!")
    assert result["rook"].startswith("Nobody can win your rook on d2.")
    assert result["shown"] == ["This is the dangerRe1# is threatened. Now find a safe move.", ["bad"]]
    assert result["days"] == [{"tries": 1, "right": 1, "seen": 2, "spotted": 0}]
    assert result["off"] == [None, False]


def test_reasons_in_the_game_review(tmp_path):
    result = run_in_browser(page.render_page(build(short_game_tables(tmp_path / "data"))), HELPERS + """
        location.hash = "#games/0/4";
        await wait(50);
        const log = {}, box = () => document.querySelector(".reasons");
        log.closed = [box().open, box().querySelector("summary").textContent, why()];
        box().open = true;
        await wait(50);
        key("ArrowRight");
        log.theirs = box();                                     // only your own moves are explained
        key("ArrowLeft");
        log.stays = box().open;
        button("Find better moves").click();
        play("d8", "h4");
        log.found = why();
        return log;
    """, tmp_path)
    mate = "The queen on h4 gives check. Nothing can take it or step in between."
    assert result["closed"][:2] == [False, "Why Qh4#?"] and result["closed"][2][0] == mate
    assert result["theirs"] is None and result["stays"] is True and result["found"][0] == mate


def test_looking_around_after_a_puzzle(tmp_path):
    result = run_in_browser(page.render_page(build(short_game_tables(tmp_path / "data"))), HELPERS + """
        const log = {}, line = () => document.getElementById("line").textContent;
        log.asked = [bars().hidden, document.getElementById("line")];
        button("Hint").click();
        log.hint = [text(), arrows(), Object.values(saved().cards).map((c) => [c.tries, c.right])];
        play("d8", "h4");
        log.solved = [line(), bars()];
        button("Take back").click();
        log.before = [line(), arrows()];
        play("g8", "f6");
        play("b1", "c3");
        log.free = [line(), bars().win];
        button("Your move: d6").click();
        log.played = [line(), arrows()];
        key("ArrowLeft");
        log.back = line();
        button("The answer").click();
        log.answer = line();
        log.cards = Object.values(saved().cards).map((c) => [c.tries, c.right]);
        return log;
    """, tmp_path)
    assert result["asked"] == [True, None]
    assert result["hint"] == ["Hint: look at the queen on d8With a hint, the puzzle comes back soon.", ["accent"], [[1, 0]]]
    text, shown = result["solved"]
    assert text == "2… Qh4# · checkmate" and shown["win"].startswith("You 100%") and not shown["hidden"]
    assert result["before"] == ["Before the move · you mate in 1", ["accent"]]
    assert result["free"][0] == "2… Nf6 3. Nc3 · not analysed" and "not analysed" in result["free"][1]
    assert result["played"] == ["2… d6 · +1.5", ["bad"]] and result["back"] == "Before the move · you mate in 1"
    assert result["answer"] == text and result["cards"] == [[1, 0]]                    # looking around is not counted


def test_accuracy_of_the_games_shown(tmp_path):
    rows, games = [], []
    for i, (color, accuracy, opening) in enumerate((("white", 60, "Alpha"), ("black", 80, "Beta"), ("white", 100, "Gamma")), start=1):
        rows.append(move(chess.Board().epd(), "e2e4", "e2e4", match_id=f"m{i}"))
        games.append(game(f"m{i}", sequence=i, date=f"2026-01-0{i}", player_color=color, player_accuracy=accuracy,
                          opponent_accuracy=50, player_accuracy_opening=accuracy, opponent_accuracy_opening=55, opening=opening))
    result = run_in_browser(page.render_page(build(write_tables(tmp_path / "data", rows, games))), HELPERS + """
        location.hash = "#games";
        await wait(50);
        const averages = () => [...document.querySelectorAll(".accuracy tbody tr")].map((r) => [...r.cells].map((c) => c.textContent).join(" "));
        const log = { all: averages(), dots: document.querySelectorAll(".graph .game").length - 1 };
        log.total = document.querySelector(".scroll .totals").cells[2].textContent;
        const search = document.querySelector("input");
        const find = (words) => { search.value = words; search.dispatchEvent(new Event("input")); };
        const svg = document.querySelector(".graph svg"), box = svg.getBoundingClientRect();
        svg.dispatchEvent(new PointerEvent("pointermove", { clientX: box.right - 2, clientY: box.y + 20 }));
        log.tip = document.querySelector(".tip").textContent;
        find("beta");
        log.one = [averages(), document.querySelectorAll(".graph").length];
        find("nothing");
        log.none = document.querySelectorAll(".accuracy").length;
        find("");
        document.querySelector(".graph svg").dispatchEvent(new MouseEvent("click", { clientX: box.x + 2, clientY: box.y + 20 }));
        await wait(50);
        log.opened = location.hash;
        return log;
    """, tmp_path)
    assert result["all"] == ["All games 80.0% 50.0%", "As White 80.0% 50.0%", "As Black 80.0% 50.0%",
                             "Opening 80.0% 55.0%", "Middlegame – –", "Endgame – –"]
    assert result["dots"] == 3 and result["total"] == "80.0%"
    assert result["tip"] == "100.0% 2026-01-03, won against Neural v2 500"
    assert result["one"][0][:2] == ["All games 80.0% 50.0%", "As White – –"] and result["one"][1] == 0
    assert result["none"] == 0 and result["opened"] == "#games/2"                      # the oldest game is the last in the list


# Known numbers of positions after so many moves: https://www.chessprogramming.org/Perft_Results
MOVE_COUNTS = [
    (chess.STARTING_FEN, 3, 8902),
    ("r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1", 3, 97862),
    ("8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1", 4, 43238),
    ("r3k2r/Pppp1ppp/1b3nbN/nP6/BBP1P3/q4N2/Pp1P2PP/R2Q1RK1 w kq - 0 1", 3, 9467),
    ("rnbq1k1r/pp1Pbppp/2p5/8/2B5/8/PPP1NnPP/RNBQK2R w KQ - 1 8", 3, 62379),
]


def test_the_computer_knows_the_rules_and_plays_sensibly(data, tmp_path):
    result = run_in_browser(page.render_page(data), f"""
        const log = {{ counts: {json.dumps(MOVE_COUNTS)}.map(([fen, depth]) => createEngine(fen).count(depth)) }};
        const careful = () => 0, each = (fen) => Object.keys(LEVELS).map((level) => computerMove(fen, level, careful));
        log.mate = each("6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 1");
        log.queen = each("4k3/8/8/3q4/8/2N5/8/4K3 w - - 0 1");
        log.mateInTwo = computerMove("{MATE_IN_2} 0 1", "strong", careful);
        log.over = computerMove("7k/5Q2/6K1/8/8/8/8/8 b - - 0 1");
        // However careless it is, the move has to be legal.
        const chess = new Chess();
        for (let k = 0; k < 60 && !chess.game_over(); k++) {{
            const uci = computerMove(chess.fen(), "easy");
            if (!chess.move(splitUci(uci))) log.illegal = [chess.fen(), uci];
        }}
        return log;
    """, tmp_path)
    assert result["counts"] == [count for _, _, count in MOVE_COUNTS]
    assert result["mate"] == ["a1a8"] * 3 and result["queen"] == ["c3d5"] * 3
    board = chess.Board(f"{MATE_IN_2} 0 1")
    board.push_uci(result["mateInTwo"])
    assert all(can_mate(board, reply) for reply in list(board.legal_moves))
    assert result["over"] is None and "illegal" not in result


def can_mate(board, reply):
    after = board.copy()
    after.push(reply)
    return any(after.gives_check(m) and is_mate(after, m) for m in after.legal_moves)


def is_mate(board, move):
    after = board.copy()
    after.push(move)
    return after.is_checkmate()


PLAYING = HELPERS + """
const status = () => document.getElementById("status").textContent;
const line = () => document.getElementById("line").textContent;
const row = () => [...document.querySelector("tbody tr").children].map((cell) => cell.textContent);
const link = (label) => [...document.querySelectorAll("a")].find((a) => a.textContent === label);
const open = async (hash) => { location.hash = hash; await wait(50); };
let answers = [];                                           // what the computer plays, instead of thinking
computerMove = () => answers.shift();
"""


def test_finishing_a_game_that_was_won(tmp_path):
    data = build(short_game_tables(tmp_path / "data", player_result="loss"))
    [unfinished] = data["unfinished"]
    assert (unfinished["game"], unfinished["ply"]) == (0, 5)       # mate in one, again
    assert unfinished["fen"].startswith("rnbqkbnr/ppp2ppp/3p4/4p3/6P1/P4P2/1PPPP2P/RNBQKBNR b")
    result = run_in_browser(page.render_page(data), PLAYING + """
        const log = {};
        await open("#play");
        log.count = document.getElementById("unfinished").textContent;
        log.row = row();
        button("Play").click();
        await wait(50);
        log.start = [document.querySelector("#view h2").textContent, board().firstChild.dataset.square, status()];
        play("c8", "g4");
        log.careful = [status(), arrows(), line()];
        answers = ["f3g4"];
        button("Play Bxg4 anyway").click();
        log.thinking = status();
        await wait(500);
        log.answer = [status(), line(), document.getElementById("material").textContent];
        button("Take back").click();
        log.back = line();
        play("d8", "h4");
        log.helped = [status(), Object.values(saved().plays)];
        button("Start again").click();
        play("d8", "h4");
        log.won = [status(), Object.entries(saved().plays), link("See it in the game").hash];
        await open("#play");
        log.after = [document.getElementById("unfinished").textContent, row()[3]];
        return log;
    """, tmp_path)
    assert result["count"].startswith("You were winning this game and did not win.")
    assert result["row"][1].startswith("Lost against") and result["row"][2:4] == ["you mate in 1, move 3", "–"]
    assert result["start"] == ["You play Black", "h1", "Your moveWin it this time."]
    assert result["careful"][0].startswith("Careful with Bxg4The pawn on f3 can take your bishop on g4.")
    assert result["careful"][1:] == [["bad"], "No moves yet."]
    assert result["thinking"] == "The computer is thinking…"
    assert result["answer"] == ["Your moveThe computer played fxg4.", "3… Bxg4 4. fxg4", "Pieces: you are 2 points behind."]
    assert result["back"] == "No moves yet."
    assert result["helped"][0].startswith("You won!Checkmate. You had some help.")
    assert result["helped"][1] == [{"tries": 1, "right": 0}]
    [[position, record]] = result["won"][1]
    assert result["won"][0].startswith("You won!Checkmate.") and "help" not in result["won"][0]
    assert position == "rnbqkbnr/ppp2ppp/3p4/4p3/6P1/P4P2/1PPPP2P/RNBQKBNR b KQkq -" and record == {"tries": 2, "right": 1}
    assert result["won"][2] == "#games/0/5"
    assert "Won so far: 1 of 1." in result["after"][0] and result["after"][1] == "✓ Won"


def test_playing_a_new_game(data, tmp_path):
    data["unfinished"] = []
    result = run_in_browser(page.render_page(data), PLAYING + """
        const log = {};
        await open("#play/nonsense/w");                     // not a position: the list
        log.none = document.querySelector("#view").textContent.includes("There is no game");
        document.querySelector("select").value = "easy";
        document.querySelector("select").dispatchEvent(new Event("change"));
        answers = ["e7e5"];
        button("Play White").click();
        await wait(50);
        log.level = document.querySelector("select").value;
        log.disabled = button("Take back").disabled;
        play("e2", "e4");
        await open("#games");                               // away and back again
        await wait(500);
        await open("#play");
        link("Go on with your game").click();
        await wait(500);
        log.resumed = line();
        key("ArrowLeft");
        log.back = line();
        answers = ["b8c6", "c6b8", "b8c6", "c6b8"];
        for (const [from, to] of [["g1", "f3"], ["f3", "g1"], ["g1", "f3"], ["f3", "g1"]]) { play(from, to); await wait(400); }
        log.draw = [status(), square("e2").tabIndex];
        answers = ["e2e4"];
        await open("#play");
        button("Play Black").click();                       // the computer begins
        await wait(500);
        log.black = [line(), board().firstChild.dataset.square, status()];
        await open(playLink("4k3/8/8/3q4/8/2N5/8/4K3 b - - 7 40", "b"));
        button("What is threatened?").click();
        log.threat = [status(), arrows()];
        await open(playLink("6qk/8/8/8/8/8/8/K7 b - - 0 1", "b"));
        play("g8", "b3");
        log.stalemate = status();
        document.querySelector("input[type=checkbox]").click();
        play("g8", "b3");
        log.drawn = status();
        log.plays = saved();
        return log;
    """, tmp_path)
    assert result["none"] and result["level"] == "easy" and result["disabled"]
    assert (result["resumed"], result["back"]) == ("1. e4 e5", "No moves yet.")
    assert result["draw"][0].startswith("A drawThe same position came up three times.") and result["draw"][1] == -1
    assert result["black"] == ["1. e4", "h1", "Your moveThe computer played e4."]
    assert result["threat"] == ["This is threatenedThe knight on c3 attacks your queen on d5.", ["bad"]]
    assert "That is stalemate" in result["stalemate"] and result["drawn"].startswith("A drawStalemate")
    assert result["plays"] is None                          # only the listed games are kept


def test_positions_can_be_played_out(tmp_path):
    data = build(short_game_tables(tmp_path / "data"))
    assert data["unfinished"] == []                         # you won this one
    result = run_in_browser(page.render_page(data), PLAYING + """
        const log = {}, target = (label) => { const a = link(label); return a && !a.hidden ? a.getAttribute("href") : null; };
        await open("#games/0/3");
        log.game = target("Play from here");
        play("b8", "c6");
        log.tried = target("Play from here");
        await open("#games/0/6");
        log.over = target("Play from here");
        await open("#train");
        button("Show the answer").click();
        log.mate = target("Play it out");
        button("Take back").click();
        log.puzzle = target("Play it out");
        location.hash = log.puzzle;
        await wait(50);
        log.playing = [document.querySelector("#view h2").textContent, status()];
        return log;
    """, tmp_path)
    assert result["game"] == "#play/rnbqkbnr_pppp1ppp_8_4p3_6P1_5P2_PPPPP2P_RNBQKBNR.b.KQkq.g3.0.2/b"
    assert result["tried"].startswith("#play/r1bqkbnr_pppp1ppp_2n5") and result["tried"].endswith("/b")
    assert result["over"] is None and result["mate"] is None
    assert result["puzzle"].endswith("/b") and result["playing"] == ["You play Black", "Your moveMove a piece to begin."]


def test_warnings_before_giving_something_away(data, tmp_path):
    cases = [
        # position, move, what the warning says (None: no warning)
        ("4k3/8/8/3p4/8/8/8/3QK3 w - - 0 1", "d1d5", None),                         # nothing takes back
        ("4k3/8/4p3/3p4/8/8/8/3QK3 w - - 0 1", "d1d5", "The pawn on e6 can take your queen on d5."),
        ("3rk3/8/4p3/3q4/8/8/8/3QK3 w - - 0 1", "d1d5", None),                      # a queen for a queen
        ("4k3/8/8/8/1b6/8/1P6/R3K3 w Q - 0 1", "e1e2", None),                       # nothing hangs
        ("6k1/8/8/8/8/8/r4PPP/1R4K1 w - - 0 1", "b1c1", None),
        ("1r4k1/8/8/8/8/8/5PPP/R5K1 w - - 0 1", "a1a8", "The rook on b8 can take your rook on a8."),
        ("r5k1/8/8/8/8/8/5PPP/3R2K1 w - - 0 1", "d1d8", "The rook on a8 can take your rook on d8."),
        ("4r1k1/8/8/8/8/8/3N1PPP/6K1 w - - 0 1", "d2c4", "Re1# would be checkmate."),
        ("k7/8/1K6/8/8/8/8/2Q5 w - - 0 1", "c1c7", "That is stalemate: the game would be a draw."),
        ("4k3/8/8/3p4/4P3/8/8/4K3 w - - 0 1", "e1e2", None),                        # only a pawn
        ("8/7k/8/2b5/3Q4/8/8/K7 w - - 0 1", "a1a2", "The bishop on c5 can take your queen on d4."),
        ("k7/8/8/8/8/1r6/8/K1Q5 w - - 0 1", "a1a2", None),
    ]
    for fen, uci, _ in cases:
        assert chess.Move.from_uci(uci) in chess.Board(fen).legal_moves and chess.Board(fen).is_valid(), fen
    found = run_in_browser(page.render_page(data), f"""
        return {json.dumps(cases)}.map(([fen, uci]) => givesAway(fen, uci)?.text ?? null);
    """, tmp_path)
    assert found == [expected for _, _, expected in cases]
