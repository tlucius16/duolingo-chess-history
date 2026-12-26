"use strict";

// What is known about a position, in words and as two bars. `info` is
// { cp, mate, over }: the evaluation from White's side in centipawns, a forced
// mate if there is one (> 0: White gives it), and "checkmate", "stalemate" or
// "draw" when the game ends there. null: nobody has analysed the position.
// `sign` is 1 when you are White and -1 when you are Black.
const BAR_PAWNS = 5;        // the evaluation bar is full from here on

/** lichess's formula: -1 is a certain loss, 1 a certain win. */
function winningChances(cp) {
    return 2 / (1 + Math.exp(-0.00368208 * Math.max(-1000, Math.min(1000, cp)))) - 1;
}

/** Your chance to win in percent; a draw counts as half a win. */
function winPercent(info, sign) {
    if (info.over) return info.over !== "checkmate" ? 50 : info.cp * sign > 0 ? 100 : 0;
    return 50 + 50 * winningChances(info.cp * sign);
}

function evalText(info, sign) {
    if (info.over) return info.over;
    if (info.mate) return info.mate * sign > 0 ? `you mate in ${Math.abs(info.mate)}` : `you get mated in ${Math.abs(info.mate)}`;
    const pawns = info.cp * sign / 100;
    return `${pawns > 0 ? "+" : pawns < 0 ? "−" : ""}${Math.abs(pawns).toFixed(1)}`;
}

/** The end of the game in a position, as info; null while it goes on. */
function gameOver(chess) {
    if (chess.in_checkmate()) return { cp: chess.turn() === "w" ? -1000 : 1000, over: "checkmate" };
    if (chess.in_stalemate()) return { cp: 0, over: "stalemate" };
    return chess.insufficient_material() ? { cp: 0, over: "draw" } : null;
}

/** The same for positions that are the same: en passant only counts when it can be played. */
function positionKey(chess) {
    const [pieces, turn, castling, square] = chess.fen().split(" ");
    const enPassant = square !== "-" && chess.moves({ verbose: true }).some((move) => move.flags.includes("e"));
    return [pieces, turn, castling, enPassant ? square : "-"].join(" ");
}

/**
 * The evaluations of one game by position. Stockfish's choice in each of them
 * is worth as much as the position was, so the position after it is known too.
 */
function gameEvaluations(game) {
    const chess = new Chess(), known = new Map(), expected = new Map();
    for (let k = 0; k <= game.uci.length; k++) {
        const info = gameOver(chess) ?? { cp: game.evals[k], mate: game.mate[k] };
        known.set(positionKey(chess), info);
        if (game.best[k]) {
            const giving = info.mate && info.mate > 0 === (chess.turn() === "w");
            chess.move(splitUci(game.best[k]));
            expected.set(positionKey(chess), gameOver(chess) ??
                { cp: info.cp, mate: giving ? info.mate - Math.sign(info.mate) : info.mate });
            chess.undo();
        }
        if (k < game.uci.length) chess.move(splitUci(game.uci[k]));
    }
    return {
        of(fen) {
            const position = new Chess(fen), key = positionKey(position);
            return gameOver(position) ?? known.get(key) ?? expected.get(key) ?? null;
        },
    };
}

/**
 * The board with an evaluation bar beside it and your chance to win below it.
 * set(info, { sign, flipped }) fills both; without info they are empty, and
 * `hidden` keeps their place without showing them.
 */
function withBars(board) {
    const white = el("div", { className: "white" }), number = el("span");
    const evalBar = el("div", { className: "eval-bar", role: "img" }, white, number);
    const you = el("b"), them = el("b"), fill = el("div");
    const text = el("span", { className: "muted" });
    const win = el("div", { className: "win" },
        el("div", { className: "win-text small" }, el("span", {}, "You ", you), text, el("span", {}, "Opponent ", them)),
        el("div", { className: "win-bar" }, fill));
    win.title = "Chance to win, from Stockfish's evaluation with lichess's formula. A draw counts as half a win.";
    const root = el("div", { className: "board-area" }, board.root, evalBar, win);

    function set(info, { sign, flipped, hidden = false }) {
        root.classList.toggle("no-bars", hidden);
        root.classList.toggle("unknown", !info);
        evalBar.classList.toggle("flipped", flipped);
        const percent = info && Math.round(winPercent(info, sign));
        text.textContent = info ? "Chance to win" : "Chance to win: this position was not analysed";
        you.textContent = info ? `${percent}%` : "";
        them.textContent = info ? `${100 - percent}%` : "";
        fill.style.width = `${info ? percent : 0}%`;
        const decided = info && (info.over === "checkmate" || info.mate);
        const share = !info || info.over && !decided ? 0.5
            : decided ? (info.mate || info.cp) > 0 ? 1 : 0
            : Math.max(0.03, Math.min(0.97, 0.5 + info.cp / 200 / BAR_PAWNS));
        white.style.height = `${100 * share}%`;
        number.textContent = !info ? "?" : info.over ? { checkmate: "#", stalemate: "½", draw: "½" }[info.over]
            : info.mate ? `M${Math.abs(info.mate)}` : Math.abs(info.cp / 100).toFixed(1);
        number.className = share >= 0.5 ? "by-white" : "by-black";
        evalBar.title = info ? `Evaluation from your side: ${evalText(info, sign)}` : "This position was not analysed";
        evalBar.setAttribute("aria-label", evalBar.title);
    }
    return { root, set };
}
