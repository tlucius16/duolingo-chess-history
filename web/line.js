"use strict";

/** Moves tried out from a position. Both sides can be played, and every move can be taken back. */
function createLine(start) {
    const chess = new Chess(start), moves = [];
    return {
        moves,
        fen: () => chess.fen(),
        last: () => moves[moves.length - 1] ?? null,
        play(...ucis) {
            for (const uci of ucis) moves.push(chess.move(splitUci(uci)));
            return this;
        },
        takeBack() { chess.undo(); moves.pop(); },
        /** "12. Nf3 Nc6 13. Bb5" */
        text() {
            let number = Number(start.split(" ")[5]);
            return moves.map((move, i) => {
                if (move.color === "w") return `${number}. ${move.san}`;
                number += 1;
                return i ? move.san : `${number - 1}… ${move.san}`;
            }).join(" ");
        },
    };
}

/**
 * What follows a move, in a sentence: "What follows: 12. Nxe4 d5 …". Every move is a link, and onPick gets
 * all moves up to it. The verdict compares the pieces with those before the first move.
 */
function followText(title, fen, [uci, ...next], onPick, value = "") {
    const chess = new Chess(fen), nodes = [];
    chess.move(splitUci(uci));
    next.forEach((move, i) => {
        const number = chess.fen().split(" ")[5], white = chess.turn() === "w", { san } = chess.move(splitUci(move));
        nodes.push(white ? `${number}. ` : i ? "" : `${number}… `, moveLink(san, () => onPick([uci, ...next.slice(0, i + 1)])), i + 1 < next.length ? " " : ". ");
    });
    const { gain, mate } = lineResult(fen, [uci, ...next]);
    const verdict = mate === true ? "That is checkmate." : mate === false ? "That is checkmate against you."
        : `By then ${gain ? `you have ${gain > 0 ? "won" : "lost"} ${points(Math.abs(gain))}` : "neither side has won anything"}${value ? ` (Stockfish: ${value})` : ""}.`;
    return el("p", { className: "small follow" }, el("strong", {}, `${title}: `), ...nodes, verdict);
}

/** The next move of the first known line that begins with the moves played, or null. */
const nextIn = (lines, played) => lines.find((line) => line.length > played.length && played.every((uci, i) => uci === line[i]))?.[played.length] ?? null;

const toUci = (move) => move.from + move.to + (move.promotion ?? "");

/** A move in a sentence that plays itself on the board when clicked. */
function moveLink(san, onclick) {
    return el("button", { type: "button", className: "link", title: `Play ${san} on the board`, onclick }, san);
}
