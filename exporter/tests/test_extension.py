"""The browser extension's scripts on a stand-in for Duolingo's match-history page."""

from __future__ import annotations

import io
import json

import chess.pgn
import pytest

from browser import run_in_browser
from duochess.settings import REPO_ROOT

FOOLS = ["f2f3", "e7e5", "g2g4", "d8h4"]
SCHOLARS = ["e2e4", "e7e5", "f1c4", "b8c6", "d1h5", "g8f6", "h5f7"]


def entry(match_id, name=None, elo=None):
    return {"matchId": match_id, "opponentName": name, "opponentEloRating": elo}


HISTORY = [entry("bot|3|c"), entry("bot|2|b"), entry("pvp|1|a", "Ana", 1041)]
DETAILS = {
    "bot|3|c": {"playerColor": "black", "outcome": "black", "moveHistory": FOOLS, "moveTimestamps": [0, 0, 1766600000000, 1]},
    "bot|2|b": {"playerColor": "white", "outcome": "white", "moveHistory": SCHOLARS, "moveTimestamps": [1766700000000]},
    "pvp|1|a": {"playerColor": "white", "outcome": "draw", "moveHistory": ["e2e4"], "moveTimestamps": [0, 0]},
}

SETUP = """
const HISTORY = %s, DETAILS = %s;
const requests = [], copied = [], downloads = [];
globalThis.browser = { runtime: { sendMessage: async (message) => {
    requests.push(message.type);
    return message.type === "GET_MATCH" ? { match: DETAILS[message.matchId] } : { matchHistory: HISTORY };
} } };
Object.defineProperty(navigator, "clipboard", { value: { writeText: async (text) => { copied.push(text); } } });
URL.createObjectURL = (blob) => { downloads.push(blob); return "blob:test"; };
HTMLAnchorElement.prototype.click = function () { downloads.push(this.download); };
window.fetch = async () => new Response(JSON.stringify({ matchHistory: HISTORY }));

const list = document.createElement("div");
document.body.append(list);
// React keeps a "fiber" on each DOM node: row element -> row component (its props) -> the list's element.
const setMatch = (row, matchId) => {
    row.__reactFiber$test = { stateNode: row, memoizedProps: {}, return: {
        stateNode: null, memoizedProps: { match: { matchId } }, return: {
            stateNode: list, memoizedProps: { selected: { matchId: "bot|2|b" } }, return: null } } };
};
const addRow = (matchId, text = "") => {
    const row = document.createElement("div");
    row.setAttribute("data-test", "chess-match-history-row");
    row.textContent = text;
    if (matchId) setMatch(row, matchId);
    list.append(row);
    return row;
};
const buttons = (row) => [...row.querySelectorAll("button")];
const pageLoadsHistory = () => fetch("https://www.duolingo.com/chess/1/5/matches?matchesLimit=20");
const copy = async (row) => { buttons(row)[1].click(); await wait(50); return copied.at(-1); };
"""


def page():
    parts = [f"<script>{SETUP % (json.dumps(HISTORY), json.dumps(DETAILS))}</script>".replace("await wait(50)", "await new Promise((r) => setTimeout(r, 50))")]
    for name in ("network-interceptor.js", "chess/chess.js", "content.js"):       # the manifest's order
        parts.append(f"<script>{(REPO_ROOT / name).read_text(encoding='utf-8')}</script>")
    return "<!DOCTYPE html><html><head><meta charset=utf-8></head><body>" + "".join(parts) + "</body></html>"


def read(pgn):
    game = chess.pgn.read_game(io.StringIO(pgn))
    assert not game.errors
    return game


def test_each_button_exports_its_own_game_whatever_the_order(tmp_path):
    result = run_in_browser(page(), """
        const [a, c, b] = ["pvp|1|a", "bot|3|c", "bot|2|b"].map((id) => addRow(id));
        await pageLoadsHistory();
        await wait(300);
        const pgns = [await copy(a), await copy(c), await copy(b)];
        buttons(c)[0].click();
        await wait(50);
        const [blob, name] = downloads;
        return { pgns, file: await blob.text(), name, requests };
    """, tmp_path)
    ana, fools, scholars = map(read, result["pgns"])
    assert (ana.headers["Black"], ana.headers["Result"], ana.headers["Date"]) == ("Ana", "1/2-1/2", "????.??.??")
    assert "UTCDate" not in ana.headers
    assert fools.end().board().is_checkmate() and fools.headers["Black"] == "You"
    assert (fools.headers["Date"], fools.headers["UTCTime"]) == ("2025.12.24", "18:13:20")     # skips the zeros
    assert scholars.headers["Date"] == "2025.12.25" and scholars.headers["Result"] == "1-0"
    assert result["file"] == result["pgns"][1] and result["name"] == "duolingo-chess-Duolingo_Bot-bot_3_c.pgn"
    assert "GET_MATCH_HISTORY" not in result["requests"]


def test_a_row_reused_for_another_match_exports_the_new_one(tmp_path):
    result = run_in_browser(page(), """
        const row = addRow("bot|3|c");
        addRow("pvp|1|a");
        await pageLoadsHistory();
        await wait(300);
        setMatch(row, "bot|2|b");                   // no DOM change, so nothing told the extension
        return await copy(row);
    """, tmp_path)
    assert read(result).headers["Result"] == "1-0"


def test_unknown_rows_get_no_button_and_stay_on_the_page(tmp_path):
    result = run_in_browser(page(), """
        const rows = ["bot|9|new", "bot|3|c", "bot|2|b", "pvp|1|a"].map((id) => addRow(id));
        await pageLoadsHistory();
        await wait(2500);
        for (let i = 0; i < 3; i++) { list.append(document.createElement("p")); await wait(2000); }
        return { buttons: rows.map((r) => buttons(r).length), kept: rows.every((r) => r.isConnected), requests };
    """, tmp_path)
    assert result["buttons"] == [0, 2, 2, 2] and result["kept"]
    assert result["requests"] == ["GET_MATCH_HISTORY"]      # asked once, not after every change of the page


@pytest.mark.parametrize("texts, expected", [
    (["Elo adaptativo", "Elo adaptativo", "Ana Elo 1.041"], [2, 2, 2]),
    (["Ana Elo 1.041", "Elo adaptativo", "Elo adaptativo"], [0, 0, 0]),       # another order than the list
])
def test_without_react_data_positions_must_fit(tmp_path, texts, expected):
    result = run_in_browser(page(), """
        const rows = %s.map((text) => addRow(null, text));
        await pageLoadsHistory();
        await wait(300);
        return rows.map((r) => buttons(r).length);
    """ % json.dumps(texts), tmp_path)
    assert result == expected


def test_new_games_go_to_the_front_and_older_pages_to_the_end(tmp_path):
    result = run_in_browser(page(), """
        const ids = (list) => list.map((m) => m.matchId).join("");
        const m = (text) => [...text].map((matchId) => ({ matchId }));
        return [["", "cb"], ["cb", "dcb"], ["cb", "dc"], ["cb", "a"], ["cb", "ba"]]
            .map(([known, incoming]) => ids(mergeHistory(m(known), m(incoming))));
    """, tmp_path)
    assert result == ["cb", "dcb", "dcb", "cba", "cba"]
