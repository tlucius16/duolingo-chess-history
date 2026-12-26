from __future__ import annotations

import json
import re

import chess
import pytest

from browser import run_in_browser
from duochess import page
from duochess import puzzles as pz
from duochess.settings import load_move_labels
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


def short_game_tables(data_dir):
    moves, board = [], chess.Board()
    for ply, (uci, san, before, after, mate, label, best) in enumerate(SHORT_GAME, start=1):
        row = move(board.epd(), uci, best, ply=ply, ev=before, mate=mate, is_player=str(ply % 2 == 0).lower())
        moves.append({**row, "san": san, "eval_after_cp": after, "label": label})
        board.push_uci(uci)
    assert board.is_checkmate()
    games = [game(player_color="black", final_position="checkmate", end_condition="checkmate",
                  opening="Barnes Opening", player_acpl=283.3)]
    return write_tables(data_dir, moves, games)

HELPERS = """
const board = () => document.querySelector(".board");
const square = (name) => board().querySelector(`[data-square=${name}]`);
const centre = (name) => { const r = square(name).getBoundingClientRect();
    return { clientX: r.x + r.width / 2, clientY: r.y + r.height / 2, bubbles: true, button: 0 }; };
const press = (name) => { square(name).dispatchEvent(new PointerEvent("pointerdown", centre(name)));
    square(name).dispatchEvent(new PointerEvent("pointerup", centre(name))); };
const play = (from, to) => { press(from); press(to); };
const text = () => document.querySelector(".feedback")?.textContent ?? "";
const button = (label) => [...document.querySelectorAll("button")].find((b) => b.textContent === label);
const saved = () => JSON.parse(localStorage.getItem("duochess-trainer-v1"));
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
        return log;
    """, tmp_path)
    assert "stalemate" in result["stalemate"]
    assert result["other"].startswith("Correct!Stockfish's choice was Kg6, but this wins too.")
    assert result["gaps"] == [0.75, 2.75, 6.75, 15.75, 34.75, 89.75, 89.75]
    assert result["streak"] == [7, 7, 0]
    assert result["missed"] == [0, 10]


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
        const log = {};
        play("h5", "e5");
        log.played = text();
        play("h5", "f7");
        log.other = text();
        play("g1", "f3");
        log.safe = text();
        return log;
    """, tmp_path)
    assert result["played"] == ("Not Qxe5+You played this in the game. "
                                "The opponent answers Nxe5, taking the queen. Try again.")
    assert result["other"] == "Not Qxf7+The opponent answers Kxf7, taking the queen. Try again."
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
        const mine = { cards: { [id]: { ...card, tries: 6 } }, days: {} };
        log.kept = [mergeProgress(mine, log.cleaned), mine.cards[id].tries];
        log.cleaned = [Object.keys(log.cleaned.cards).length, Object.keys(log.cleaned.days)];
        return log;
    """, tmp_path)
    assert re.fullmatch(r"chess-progress-\d{4}-\d\d-\d\d\.json", result["name"])
    assert result["empty"] == "0 to review · 2 new" and result["queue"] == "0 to review · 1 new"
    assert result["loaded"] == "Loaded: 1 puzzle updated." and result["restored"]
    assert result["again"] == "Loaded: 0 puzzles updated."
    assert result["bad"] == ["That is not a saved progress file."] * 2
    assert result["cleaned"] == [1, ["2026-01-01"]] and result["kept"] == [0, 6]     # more tries here: kept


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
        const log = {}, caption = () => document.querySelector(".review [aria-live]").textContent;
        const key = (name) => document.dispatchEvent(new KeyboardEvent("keydown", { key: name, bubbles: true }));
        play("d8", "h4");                                       // solve the puzzle, then follow it into the game
        [...document.querySelectorAll("a")].find((a) => a.textContent === "See it in the game").click();
        await wait(50);
        log.title = document.querySelector("h2").textContent;
        log.miss = caption();
        log.summary = [...document.querySelectorAll(".summary tbody tr")].map((r) => [...r.cells].map((c) => c.textContent).join(" "));
        log.moves = [...document.querySelectorAll(".moves button")].map((b) => b.title);
        log.arrows = document.querySelectorAll(".arrows g").length;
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
        log.head = cells(document.querySelector("thead tr"));
        log.rows = [...document.querySelectorAll("tbody tr")].map(cells);
        log.totals = cells(document.querySelector(".totals"));
        const search = document.querySelector("input");
        search.value = "sicilian";
        search.dispatchEvent(new Event("input"));
        log.filtered = document.querySelectorAll("tbody tr").length;
        log.noTotals = cells(document.querySelector(".totals"));
        key("End");                                             // the closed game no longer listens
        log.after = location.hash;
        return log;
    """, tmp_path)
    assert result["title"] == "Won as Black against Neural v2 500"
    assert result["miss"].startswith("2… d6 · +1.5")
    assert ("Your move: Miss, from you mate in 1 to +1.5. Stockfish preferred Qh4# (blue arrow). "
            "The best reply is d4 (red arrow), but your opponent missed it.") in result["miss"]
    assert result["arrows"] == 2 and result["costly"] == ["2… d6×"] and result["marks"] == 1
    assert "3. a3 · you mate in 1" in result["next"] and "Their move: Blunder" in result["next"]
    assert result["next"].endswith("The best reply is Qh4# (red arrow).")            # and that is what you played
    assert "Qh4# · checkmate" in result["end"] and result["piece"] == "h4, black queen"
    assert "Your move: Best. Stockfish's first choice" in result["end"]
    assert result["moves"] == ["Book", "Book", "Blunder", "Miss", "Blunder", "Best"]
    assert {"★Best 1 0", "≡Book 1 1", "×Miss 1 0", "??Blunder 0 2", "!!Brilliant 0 0"} <= set(result["summary"])
    assert result["hash"] == "#games/0/6" and result["start"] == "Start of the game · −0.3"
    titles = [label["symbol"] + label["title"] for label in load_move_labels()["labels"]]
    assert result["head"] == ["Date", "Result", "You", "Opponent", "Opening", "Avg. loss", *titles]
    counts = ["1" if title in ("★Best", "≡Book", "×Miss") else "0" for title in titles]
    assert result["rows"] == [["2026-01-02", "Won", "Black", "Neural v2 500", "Barnes Opening", "283", *counts]]
    assert result["totals"][-len(counts):] == counts and result["noTotals"][-len(counts):] == ["0"] * len(counts)
    assert result["filtered"] == 0 and result["after"] == "#games"
