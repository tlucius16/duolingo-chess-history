from __future__ import annotations

import json
import re

import pytest

from browser import run_in_browser
from duochess import page
from duochess import puzzles as pz
from test_puzzles import FOOLS_MATE, MISSED_MATE, STALEMATED, TWO_MATES, game, move, write_tables

MATE_CHOICE = move(TWO_MATES, "g6f6", "d1d8", match_id="m2", ply=9, ev=1000, mate=1)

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


@pytest.fixture
def report(tmp_path):
    data = write_tables(tmp_path / "data", [MISSED_MATE, MATE_CHOICE], [game(), game("m2", date="2026-02-02")])
    return pz.collect_puzzles(data, engine=None)


def test_page_is_self_contained_and_data_is_escaped(report):
    data = page.page_data(report)
    data["puzzles"][0]["opponent"] = "</script><script>alert(1)</script>"
    text = page.render_page(data)
    assert "{{" not in text and "alert(1)</script>" not in text
    assert not re.search(r"""(src|href)=["']https?:""", text)
    embedded = re.search(r'id="data">(.*?)</script>', text, re.S)[1]
    assert json.loads(embedded) == data


def test_puzzle_ids_are_stable_and_accept_every_mate(report):
    first, second = page.page_data(report)["puzzles"]
    assert (first["date"], second["date"]) == ("2026-02-02", "2026-01-02")     # newest first
    assert len(first["accepted"]) > 1 and first["accepted"][0] == "d1d8"
    assert second["fen"].startswith(FOOLS_MATE)
    assert second["id"] == page.puzzle_id(report.puzzles[pz.MATE][1])


def test_trainer_in_a_browser(report, tmp_path):
    result = run_in_browser(page.render_page(page.page_data(report)), HELPERS + """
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
    data = write_tables(tmp_path / "data", [STALEMATED], [game()])
    report = pz.collect_puzzles(data, engine=None)
    [p] = report.puzzles[pz.STALEMATE]
    report.puzzles[pz.STALEMATE] = [pz.replace(p, also_winning=("f1f6",))]
    result = run_in_browser(page.render_page(page.page_data(report)), HELPERS + """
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


def test_promotion_asks_for_a_piece(tmp_path):
    epd = "7k/4P3/6K1/8/8/8/8/8 w - -"          # e8=Q# and e8=R#
    row = move(epd, "g6f6", "e7e8q", ev=1000, mate=1)
    report = pz.collect_puzzles(write_tables(tmp_path / "data", [row], [game()]), engine=None)
    result = run_in_browser(page.render_page(page.page_data(report)), HELPERS + """
        play("e7", "e8");
        const choices = [...document.querySelectorAll(".promote button")].map((b) => b.getAttribute("aria-label"));
        document.querySelector(".promote [aria-label=rook]").click();
        return { choices, text: text() };
    """, tmp_path)
    assert result["choices"] == ["queen", "rook", "bishop", "knight"]
    assert result["text"].startswith("Correct!Checkmate!")
