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

const toUci = (move) => move.from + move.to + (move.promotion ?? "");

/** A move in a sentence that plays itself on the board when clicked. */
function moveLink(san, onclick) {
    return el("button", { type: "button", className: "link", title: `Play ${san} on the board`, onclick }, san);
}
