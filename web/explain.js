"use strict";

// Why a move is good, read from the board: what it takes, which threat it stops,
// what it attacks. There is no engine here: when the point of a move comes later,
// it is read from the moves that Stockfish expects to follow, if the page has them.
const PIECE_VALUE = { p: 1, n: 3, b: 3, r: 5, q: 9, k: 0 };
const DIAGONAL = [[1, 1], [1, -1], [-1, 1], [-1, -1]], STRAIGHT = [[1, 0], [-1, 0], [0, 1], [0, -1]];
const DIRECTIONS = {
    n: [[1, 2], [2, 1], [2, -1], [1, -2], [-1, -2], [-2, -1], [-2, 1], [-1, 2]],
    b: DIAGONAL, r: STRAIGHT, q: [...DIAGONAL, ...STRAIGHT], k: [...DIAGONAL, ...STRAIGHT],
};
const CENTRE = ["d4", "e4", "d5", "e5"];
const OPENING_MOVES = 12;       // "brings the knight into the game" and the like are only said this early
const MOST_LINES = 4;
const WORTH_A_WARNING = 2;      // points: a pawn is not
const ALL_SQUARES = [..."12345678"].flatMap((rank) => [..."abcdefgh"].map((file) => file + rank));

const otherSide = (color) => (color === "w" ? "b" : "w");
const listed = (items, last = "and") => (items.length < 2 ? items.join("") : `${items.slice(0, -1).join(", ")} ${last} ${items.at(-1)}`);

/** The square some steps away, or null outside the board. */
function stepFrom(square, [dx, dy], times = 1) {
    const file = square.charCodeAt(0) - 97 + dx * times, rank = Number(square[1]) + dy * times;
    return file >= 0 && file < 8 && rank >= 1 && rank <= 8 ? String.fromCharCode(97 + file) + rank : null;
}

/** The squares in one direction up to and including the first piece. */
function lineFrom(chess, square, direction) {
    const squares = [];
    for (let times = 1; ; times++) {
        const at = stepFrom(square, direction, times);
        if (!at) return squares;
        squares.push(at);
        if (chess.get(at)) return squares;
    }
}

/** The squares a piece attacks or protects. */
function reach(chess, from) {
    const { type, color } = chess.get(from);
    if (type === "p") return [-1, 1].map((dx) => stepFrom(from, [dx, color === "w" ? 1 : -1])).filter(Boolean);
    if ("nk".includes(type)) return DIRECTIONS[type].map((d) => stepFrom(from, d)).filter(Boolean);
    return DIRECTIONS[type].flatMap((d) => lineFrom(chess, from, d));
}

const piecesOf = (chess, color) => ALL_SQUARES.filter((square) => chess.get(square)?.color === color);
const attackers = (chess, square, color) => piecesOf(chess, color).filter((from) => reach(chess, from).includes(square));

/** Whether a square lies on the line between two others. */
function isBetween(square, from, to) {
    const at = (s) => [s.charCodeAt(0), Number(s[1])];
    const [[x, y], [x1, y1], [x2, y2]] = [square, from, to].map(at);
    return (x - x1) * (y2 - y1) === (y - y1) * (x2 - x1) && square !== from && square !== to &&
        x >= Math.min(x1, x2) && x <= Math.max(x1, x2) && y >= Math.min(y1, y2) && y <= Math.max(y1, y2);
}

/** The same position with this side to move. What it could do then is what it threatens. */
function withTurn(chess, color) {
    if (chess.turn() === color) return new Chess(chess.fen());
    const [pieces, , castling, , half, full] = chess.fen().split(" ");
    return new Chess([pieces, color, castling, "-", half, full].join(" "));
}

/** What a move wins, in points, once both sides have taken back on that square as long as it pays. */
function materialWon(chess, move) {
    const won = (move.captured ? PIECE_VALUE[move.captured] : 0) + (move.promotion ? PIECE_VALUE[move.promotion] - 1 : 0);
    if (!won) return 0;
    return won - Math.max(0, bestReturn(chess, move) ?? 0);
}

/** What taking back on the square of a move wins for the other side (less than 0: it loses); null if nothing can take there. */
function bestReturn(chess, move) {
    chess.move({ from: move.from, to: move.to, promotion: move.promotion });
    const [cheapest] = chess.moves({ verbose: true }).filter((m) => m.to === move.to && m.captured)
        .sort((a, b) => PIECE_VALUE[a.piece] - PIECE_VALUE[b.piece]);
    const back = cheapest ? materialWon(chess, cheapest) : null;
    chess.undo();
    return back;
}

/** Everything the side to move can win by taking or promoting, the most valuable first; one move for each square. */
function winningCaptures(chess) {
    const best = new Map();
    for (const move of chess.moves({ verbose: true })) {
        if (!move.captured && !move.promotion || move.captured === "k") continue;
        const gain = materialWon(chess, move), known = best.get(move.to);
        if (gain < 1 || known && (known.gain > gain || known.gain === gain && PIECE_VALUE[known.move.piece] <= PIECE_VALUE[move.piece])) continue;
        best.set(move.to, { move, gain, target: move.to });
    }
    return [...best.values()].sort((a, b) => b.gain - a.gain);
}

function matingMove(chess) {
    return chess.moves({ verbose: true }).find((move) => {
        chess.move(move);
        const mate = chess.in_checkmate();
        chess.undo();
        return mate;
    });
}

/**
 * What the opponent of the side to move would do if it were their turn: { captures, mate },
 * see winningCaptures. null when the side to move is in check, which comes first.
 */
function threatsAgainst(chess) {
    if (chess.in_check()) return null;
    const theirs = withTurn(chess, otherSide(chess.turn()));
    return { captures: winningCaptures(theirs).filter((c) => c.move.captured), mate: matingMove(theirs) ?? null };
}

/** Those threats in sentences. */
function threatLines(chess, { captures, mate }) {
    return [...(mate ? [`${mate.san} is threatened.`] : []), ...captures.slice(0, 3).map(({ move, target }) =>
        `The ${PIECE_NAMES[move.piece]} on ${move.from} attacks your ${PIECE_NAMES[chess.get(target).type]} on ${target}.`)];
}

/** How many points of pieces a side has more than the other. */
const lead = (chess, color) => ALL_SQUARES.map((square) => chess.get(square)).filter(Boolean)
    .reduce((sum, piece) => sum + (piece.color === color ? 1 : -1) * PIECE_VALUE[piece.type], 0);

/**
 * What a move gives away at once: { text, reply }, or null if it is not much or
 * if no other move is better. reply is the opponent's move that shows it.
 */
function givesAway(fen, uci) {
    const chess = new Chess(fen), us = chess.turn(), ahead = lead(chess, us);
    const danger = (move) => {
        const taken = (move.captured ? PIECE_VALUE[move.captured] : 0) + (move.promotion ? PIECE_VALUE[move.promotion] - 1 : 0);
        let found = { loss: 0 };
        chess.move({ from: move.from, to: move.to, promotion: move.promotion });
        if (chess.in_stalemate()) found = { loss: ahead + taken, text: "That is stalemate: the game would be a draw." };
        else if (!chess.in_checkmate()) {
            const mate = matingMove(chess), [best] = winningCaptures(chess);
            if (mate) found = { loss: 100, reply: mate, text: `${mate.san} would be checkmate.` };
            else if (best) {
                const name = `${PIECE_NAMES[best.move.piece]} on ${best.move.from}`;
                found = { loss: best.gain - taken, reply: best.move, text: best.move.captured
                    ? `The ${name} can take your ${PIECE_NAMES[best.move.captured]} on ${best.target}.` : `The ${name} can become a queen.` };
            }
        }
        chess.undo();
        return found;
    };
    const moves = chess.moves({ verbose: true }), found = danger(moves.find((move) => toUci(move) === uci));
    if (found.loss < WORTH_A_WARNING || !moves.some((move) => danger(move).loss <= found.loss - WORTH_A_WARNING)) return null;
    return { text: found.text, reply: found.reply ?? null };
}

/** What a line of moves brings the side that begins: { gain: points of pieces, mate: true if it mates, false if it is mated }. */
function lineResult(fen, ucis) {
    const chess = new Chess(fen), us = chess.turn(), before = lead(chess, us);
    for (const uci of ucis) chess.move(splitUci(uci));
    return { gain: lead(chess, us) - before, mate: chess.in_checkmate() ? chess.turn() !== us : null };
}

/** How giving something up pays off in the moves that follow; "" if they are not known. */
function payOff(result) {
    if (!result) return ".";
    if (result.mate) return ", and the moves below end in checkmate.";
    if (result.gain > 0) return `, but the moves below win it back and ${points(result.gain)} more.`;
    if (!result.gain) return ", but the moves below win it back.";
    return `. After the moves below you are still ${points(-result.gain)} down, but Stockfish counts it among the good moves.`;
}

/** Your next move in the moves that follow, when it wins something: "After Nxe4, d5 follows. It attacks …". */
function nextPoint(fen, uci, [reply, answer]) {
    if (!answer) return [];
    const chess = new Chess(fen);
    chess.move(splitUci(uci));
    const { san } = chess.move(splitUci(reply)), [point] = explainMove(chess.fen(), answer).gains;
    return point ? [`After ${san}, ${chess.move(splitUci(answer)).san} follows. ${point}`] : [];
}

/**
 * Why a move is good: { lines, attacks, dangers, gains }. The lines are sentences for
 * the side that moves, gains are those about winning something; attacks (after the move) and dangers (before it) are
 * moves to draw as arrows. `next` are the moves that follow, if Stockfish has searched them.
 */
function explainMove(fen, uci, next = []) {
    const before = new Chess(fen), after = new Chess(fen);
    const move = after.move(splitUci(uci));
    const us = move.color, them = otherSide(us);
    if (after.in_checkmate()) return { lines: explainMate(after), attacks: checksOn(after), dangers: [], gains: explainMate(after).slice(0, 1) };

    const lines = [], attacks = [], result = next.length ? lineResult(fen, [uci, ...next]) : null;
    const nameOf = (chess, square) => `${chess.get(square).color === us ? "your" : "the"} ${PIECE_NAMES[chess.get(square).type]} on ${square}`;
    const wasInCheck = before.in_check(), check = after.in_check();
    const { captures: dangers, mate: theirMate } = threatsAgainst(before) ?? { captures: [], mate: null };
    const left = winningCaptures(after);                                    // what they can take after the move
    const castled = /[kq]/.test(move.flags);
    const placeNow = (square) => (square === move.from ? move.to : square);

    if (castled) lines.push("Castling brings the king to safety and the rook into the game.");
    const won = move.captured ? materialWon(before, move) : 0, gains = [];
    if (move.captured) lines.push(...explainCapture(before, move, result, nextPoint(fen, uci, next)));
    if (won > 0) gains.push(lines.at(-1));
    if (wasInCheck) lines.push(move.captured ? "That also ends the check." : move.piece === "k" ? "It moves the king out of check." : "It blocks the check.");
    if (move.promotion) lines.push(`The pawn becomes a ${PIECE_NAMES[move.promotion]}.`);

    // What it threatens now and did not before.
    const ourTurn = withTurn(after, us), had = winningCaptures(before);
    const mate = check ? null : matingMove(ourTurn);
    const threats = winningCaptures(ourTurn).filter((t) => t.move.captured &&
        !had.some((h) => placeNow(h.target) === t.target && h.gain >= t.gain));
    const byPiece = threats.filter((t) => t.move.from === move.to), others = threats.filter((t) => t.move.from !== move.to);
    const targets = byPiece.map((t) => nameOf(after, t.target));
    const threatening = [];
    if (mate) threatening.push(`It threatens ${mate.san}, checkmate.`);
    if (check) threatening.push(checkText(after, move, targets));
    else if (byPiece.length > 1) threatening.push(byPiece[1].gain > 1 ? `It attacks ${listed(targets)} at the same time: a fork.` : `It threatens to take ${listed(targets, "or")}.`);
    else if (byPiece.length) threatening.push(`It threatens to take ${targets[0]}${worth(ourTurn, byPiece[0], them)}.`);
    for (const threat of others.slice(0, 1)) {
        const opened = isBetween(move.from, threat.move.from, threat.target), piece = nameOf(after, threat.move.from);
        threatening.push(`${opened ? `It opens a line: ${piece}` : capital(piece)} now threatens to take ${nameOf(after, threat.target)}${worth(ourTurn, threat, them)}.`);
    }
    if (mate || threats.length) gains.push(threatening[0]);
    if (check) lines.push(threatening.shift());
    attacks.push(...(mate ? [toUci(mate)] : []), ...threats.map((t) => toUci(t.move)), ...(check ? checksOn(after) : []));

    // The threats it answers: first those against the piece that moves, then the most valuable.
    if (theirMate && !matingMove(after)) lines.push(`It stops ${theirMate.san}, which was threatened.`);
    const solved = dangers.filter((d) => !left.some((l) => l.target === placeNow(d.target)));
    solved.sort((a, b) => (b.target === move.from) - (a.target === move.from) || b.gain - a.gain);
    const saved = solved.filter((d) => d.move.from === move.to).map((d) => nameOf(before, d.target));
    if (saved.length) lines.push(`That ${PIECE_NAMES[move.captured]} was attacking ${listed(saved)}.`);
    for (const { move: threat, target } of solved.filter((d) => d.move.from !== move.to).slice(0, 2)) {
        const attacker = `the ${PIECE_NAMES[threat.piece]} on ${threat.from}`, piece = nameOf(before, target);
        if (target === move.from) lines.push(`${capital(piece)} was under attack from ${attacker}. On ${move.to} it is safe.`);
        else if (check) lines.push(`${capital(attacker)} was attacking ${piece}, but the check comes first.`);
        else if (reach(after, move.to).includes(target)) lines.push(`It protects ${piece}, which ${attacker} was attacking.`);
        else if (isBetween(move.to, threat.from, target)) lines.push(`It blocks the way of ${attacker}, which was attacking ${piece}.`);
        else lines.push(`${capital(attacker)} was attacking ${piece}. Taking it no longer pays off.`);
    }

    lines.push(...threatening);
    for (const [pinned, behind] of pins(after, move.to)) {
        lines.push(`It pins ${nameOf(after, pinned)}: ${nameOf(after, behind)} stands behind it.`);
        attacks.push(move.to + pinned);
    }
    // Pieces it looks at that are protected well enough.
    const seen = reach(before, move.from);
    const pressed = reach(after, move.to).filter((square) => after.get(square)?.color === them && after.get(square).type !== "k" &&
        !seen.includes(square) && !attacks.some((a) => a.slice(2, 4) === square) && attackers(after, square, them).length);
    const enough = won >= PIECE_VALUE.n;       // winning a piece says it all
    if (pressed.length && !enough && lines.length < MOST_LINES - 1 && !left.some((l) => l.target === move.to)) {
        lines.push(`It ${threats.length ? "also " : ""}attacks ${listed(pressed.map((s) => nameOf(after, s)))}, ${pressed.length > 1 ? "which are" : "which is"} protected.`);
        attacks.push(...pressed.map((square) => move.to + square));
    }

    if (lines.length < 2 && !castled && !enough) lines.push(...explainQuietly(before, after, move));
    if (!lines.length) {
        lines.push(`It is a quiet move: it takes nothing and threatens nothing at once.${result?.mate ? " But the moves below end in checkmate."
            : result?.gain > 0 ? ` But the moves below win ${points(result.gain)}.` : ""}`, ...nextPoint(fen, uci, next));
    }
    lines.splice(MOST_LINES);
    // A pawn is not worth a warning; the piece that has just taken something was dealt with above.
    const open = left.filter((l) => l.gain > 1 && !l.move.promotion && !(l.target === move.to && move.captured)).slice(0, 2);
    if (open.length) lines.push(`Careful: ${listed(open.map((l) => nameOf(after, l.target)))} can still be taken.`);
    return { lines, gains, attacks: [...new Set(attacks)], dangers: [...(theirMate ? [toUci(theirMate)] : []), ...dangers.slice(0, 3).map((d) => toUci(d.move))] };
}

const capital = (text) => text[0].toUpperCase() + text.slice(1);
const points = (n) => `${n} point${n === 1 ? "" : "s"}`;

/** What a threat is worth, when that is less than the whole piece or the piece has no protection. */
function worth(chess, { move, gain, target }, them) {
    if (!attackers(chess, target, them).length) return ", which nothing protects";
    return gain < PIECE_VALUE[move.captured] ? `, which would win ${points(gain)}` : "";
}

function explainCapture(before, move, result, point) {
    const taken = PIECE_VALUE[move.captured], piece = PIECE_NAMES[move.captured];
    const chess = new Chess(before.fen()), back = bestReturn(chess, move);
    const gain = taken + (move.promotion ? PIECE_VALUE[move.promotion] - 1 : 0) - Math.max(0, back ?? 0);
    if (back === null) return [`It takes the ${piece} for free: nothing can take back.`];
    if (back < 0) return [`It takes the ${piece}, and taking back would cost them more than it wins.`];
    if (back === 0) return [`It wins the ${piece}: if they take back, so do you, and that is an even trade.`];
    if (gain > 0) return [`It takes the ${piece} (${points(taken)}). Even if they take back, you are ${points(gain)} ahead.`];
    const then = followUp(chess, move, -gain);
    return [gain === 0 ? `It is a trade: you take the ${piece}, and they can take back.${then}`
        : `It gives up a ${PIECE_NAMES[move.piece]} for a ${piece}${then ? `.${then}` : payOff(result)}`, ...(gain < 0 && !then ? point : [])];
}

/** What there is to win after they take back, if it is more than the move has cost. */
function followUp(chess, move, cost) {
    chess.move({ from: move.from, to: move.to, promotion: move.promotion });
    const [back] = chess.moves({ verbose: true }).filter((m) => m.to === move.to && m.captured).sort((a, b) => PIECE_VALUE[a.piece] - PIECE_VALUE[b.piece]);
    chess.move(back);
    const mate = matingMove(chess), [best] = winningCaptures(chess);
    chess.undo();
    chess.undo();
    if (mate) return ` If the ${PIECE_NAMES[back.piece]} takes back, ${mate.san} is checkmate.`;
    if (!best?.move.captured || best.gain <= cost) return "";
    return ` If the ${PIECE_NAMES[back.piece]} takes back, ${best.move.san} wins the ${PIECE_NAMES[best.move.captured]}.`;
}

function checkText(after, move, targets) {
    const answers = after.moves().length;
    const few = answers === 1 ? " There is only one legal answer." : "";
    const direct = reach(after, move.to).includes(kingSquare(after, after.turn()));
    if (!direct) return `It uncovers a check${targets.length ? ` and attacks ${listed(targets)} at the same time` : ""}.${few}`;
    return targets.length ? `It gives check and attacks ${listed(targets)} at the same time: a fork.${few}` : `It gives check.${few}`;
}

const kingSquare = (chess, color) => piecesOf(chess, color).find((square) => chess.get(square).type === "k");

function checksOn(chess) {
    const king = kingSquare(chess, chess.turn());
    return attackers(chess, king, otherSide(chess.turn())).map((from) => from + king);
}

/** Pieces that a bishop, rook or queen holds in front of the king or of a queen: [pinned, behind]. */
function pins(chess, from) {
    const { type, color } = chess.get(from), found = [];
    if (!"brq".includes(type)) return found;
    for (const direction of DIRECTIONS[type]) {
        const first = lineFrom(chess, from, direction).at(-1), front = first && chess.get(first);
        if (!front || front.color === color || "kq".includes(front.type)) continue;
        const second = lineFrom(chess, first, direction).at(-1), behind = second && chess.get(second);
        if (behind?.color === front.color && (behind.type === "k" || behind.type === "q" && type !== "q")) found.push([first, second]);
    }
    return found;
}

/** The plain reasons for a move that neither takes nor threatens much. */
function explainQuietly(before, after, move) {
    const lines = [], white = move.color === "w", early = Number(before.fen().split(" ")[5]) <= OPENING_MOVES;
    const file = move.to[0], pieces = ALL_SQUARES.map((square) => after.get(square)).filter(Boolean);
    if (early && "nb".includes(move.piece) && move.from[1] === (white ? "1" : "8")) lines.push(`It brings the ${PIECE_NAMES[move.piece]} into the game.`);
    if (move.piece === "p") {
        const steps = white ? 8 - Number(move.to[1]) : Number(move.to[1]) - 1;
        if (steps && steps < 5 && isPassed(after, move.to)) lines.push(`No pawn can stop this one, and it has ${steps} step${steps === 1 ? "" : "s"} to go.`);
        const opened = piecesOf(after, move.color).filter((square) => square !== move.to && "bq".includes(after.get(square).type) &&
            reach(after, square).length >= reach(before, square).length + 2);
        if (early && opened.length) lines.push(`It opens a line for your ${listed(opened.map((square) => PIECE_NAMES[after.get(square).type]))}.`);
    }
    if (move.piece === "r" && move.from[0] !== file && ![..."12345678"].some((rank) => after.get(file + rank)?.type === "p")) {
        lines.push(`It puts the rook on the open ${file}-file.`);
    }
    const centre = CENTRE.filter((square) => reach(after, move.to).includes(square));
    if (early && "pnb".includes(move.piece) && centre.length) lines.push(`It controls ${listed(centre)} in the centre.`);
    const middle = (square) => Math.max(Math.abs(square.charCodeAt(0) - 100.5), Math.abs(Number(square[1]) - 4.5));
    if (move.piece === "k" && !pieces.some((p) => p.type === "q") && middle(move.to) < middle(move.from)) {
        lines.push("It brings the king closer to the middle, where it is strong once the queens are gone.");
    }
    return lines;
}

function isPassed(chess, square) {
    const { color } = chess.get(square), ahead = color === "w" ? 1 : -1;
    if (chess.moves({ verbose: true }).some((move) => move.flags.includes("e"))) return false;
    for (const dx of [-1, 0, 1]) for (let n = 1; n < 8; n++) {
        const at = stepFrom(square, [dx, ahead * n]), piece = at && chess.get(at);
        if (piece && piece.type === "p" && piece.color !== color) return false;
    }
    return true;
}

/** Why a position is checkmate. */
function explainMate(chess) {
    const them = chess.turn(), us = otherSide(them), king = kingSquare(chess, them);
    const checks = attackers(chess, king, us), lines = [];
    const name = (square) => `${PIECE_NAMES[chess.get(square).type]} on ${square}`;
    if (checks.length > 1) lines.push(`The ${listed(checks.map(name))} give check together, so only a king move could help.`);
    else {
        const [from] = checks, near = reach(chess, king).includes(from);
        const guards = attackers(chess, from, us);
        lines.push(near ? `The ${name(from)} gives check, and the king cannot take it: the ${name(guards[0] ?? from)} protects it.`
            : chess.get(from).type === "n" ? `The ${name(from)} gives check, and nothing can take it.`
            : `The ${name(from)} gives check. Nothing can take it or step in between.`);
    }
    const around = reach(chess, king).filter((square) => !checks.includes(square)).sort();
    const own = around.filter((square) => chess.get(square)?.color === them), covered = around.filter((square) => !own.includes(square));
    if (around.length) lines.push(`The king has no square: ${[covered.length ? `${listed(covered)} ${covered.length > 1 ? "are" : "is"} covered` : "",
        own.length ? `its own ${own.length > 1 ? "pieces stand" : `${PIECE_NAMES[chess.get(own[0]).type]} stands`} on ${listed(own)}` : ""].filter(Boolean).join(", and ")}.`);
    return lines;
}
