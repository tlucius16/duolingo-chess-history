"use strict";

// The computer you can play against: a small chess engine of its own, so that
// the page needs no other program and no network. It looks a few moves ahead
// (alpha-beta search, captures to the end), counts material and prefers good
// squares. It is far weaker than Stockfish, so the evaluations on this page never
// come from it. The levels make it weaker still by blurring its judgement: like
// people, it plays most moves well and is careless now and then.
const LEVELS = {
    easy: { title: "Easy", depth: 1, blur: 300 },
    normal: { title: "Normal", depth: 2, blur: 100 },
    strong: { title: "Strong", depth: 4, blur: 8, spare: 40000 },   // spare: looks further ahead when so few positions were enough
};
const NODE_LIMIT = 250000;      // positions to look at: about half a second
const MOST_DEPTH = 12;

/** The computer's move in a position, as UCI; null if the game is over. `random` gives numbers from 0 to 1. */
function computerMove(fen, level = "normal", random = Math.random) {
    const { depth, blur, spare = 0 } = LEVELS[level];
    const careless = -Math.log(1 - random()) * blur;                // this move's blur: mostly small, sometimes large
    const noise = () => careless * Math.sqrt(-2 * Math.log(1 - random())) * Math.cos(2 * Math.PI * random());
    let best = null;
    for (const { uci, score } of createEngine(fen).search(depth, 4 * careless, spare)) {
        const value = score + noise();
        if (!best || value > best.value) best = { uci, value };
    }
    return best?.uci ?? null;
}

const MATE_VALUE = 30000;
const [PAWN, KNIGHT, BISHOP, ROOK, QUEEN, KING] = [1, 2, 3, 4, 5, 6];
const WORTH = [0, 100, 320, 330, 500, 900, 0];
const LETTERS = " pnbrqk";
// What a square adds for White, from a8 to h1 (Tomasz Michniewski's "simplified evaluation function").
const SQUARE_BONUS = [null,
    [0, 0, 0, 0, 0, 0, 0, 0, 50, 50, 50, 50, 50, 50, 50, 50, 10, 10, 20, 30, 30, 20, 10, 10, 5, 5, 10, 25, 25, 10, 5, 5,
        0, 0, 0, 20, 20, 0, 0, 0, 5, -5, -10, 0, 0, -10, -5, 5, 5, 10, 10, -20, -20, 10, 10, 5, 0, 0, 0, 0, 0, 0, 0, 0],
    [-50, -40, -30, -30, -30, -30, -40, -50, -40, -20, 0, 0, 0, 0, -20, -40, -30, 0, 10, 15, 15, 10, 0, -30, -30, 5, 15, 20, 20, 15, 5, -30,
        -30, 0, 15, 20, 20, 15, 0, -30, -30, 5, 10, 15, 15, 10, 5, -30, -40, -20, 0, 5, 5, 0, -20, -40, -50, -40, -30, -30, -30, -30, -40, -50],
    [-20, -10, -10, -10, -10, -10, -10, -20, -10, 0, 0, 0, 0, 0, 0, -10, -10, 0, 5, 10, 10, 5, 0, -10, -10, 5, 5, 10, 10, 5, 5, -10,
        -10, 0, 10, 10, 10, 10, 0, -10, -10, 10, 10, 10, 10, 10, 10, -10, -10, 5, 0, 0, 0, 0, 5, -10, -20, -10, -10, -10, -10, -10, -10, -20],
    [0, 0, 0, 0, 0, 0, 0, 0, 5, 10, 10, 10, 10, 10, 10, 5, -5, 0, 0, 0, 0, 0, 0, -5, -5, 0, 0, 0, 0, 0, 0, -5,
        -5, 0, 0, 0, 0, 0, 0, -5, -5, 0, 0, 0, 0, 0, 0, -5, -5, 0, 0, 0, 0, 0, 0, -5, 0, 0, 0, 5, 5, 0, 0, 0],
    [-20, -10, -10, -5, -5, -10, -10, -20, -10, 0, 0, 0, 0, 0, 0, -10, -10, 0, 5, 5, 5, 5, 0, -10, -5, 0, 5, 5, 5, 5, 0, -5,
        0, 0, 5, 5, 5, 5, 0, -5, -10, 5, 5, 5, 5, 5, 0, -10, -10, 0, 5, 0, 0, 0, 0, -10, -20, -10, -10, -5, -5, -10, -10, -20],
    [-30, -40, -40, -50, -50, -40, -40, -30, -30, -40, -40, -50, -50, -40, -40, -30, -30, -40, -40, -50, -50, -40, -40, -30, -30, -40, -40, -50, -50, -40, -40, -30,
        -20, -30, -30, -40, -40, -30, -30, -20, -10, -20, -20, -20, -20, -20, -20, -10, 20, 20, 0, 0, 0, 0, 20, 20, 20, 30, 10, 0, 0, 10, 30, 20]];
const KING_IN_THE_ENDGAME = [-50, -40, -30, -20, -20, -30, -40, -50, -30, -20, -10, 0, 0, -10, -20, -30, -30, -10, 20, 30, 30, 20, -10, -30,
    -30, -10, 30, 40, 40, 30, -10, -30, -30, -10, 30, 40, 40, 30, -10, -30, -30, -10, 20, 30, 30, 20, -10, -30, -30, -30, 0, 0, 0, 0, -30, -30,
    -50, -30, -30, -30, -30, -30, -30, -50];
const JUMPS = [null, null, [-33, -31, -18, -14, 14, 18, 31, 33], [-17, -15, 15, 17], [-16, -1, 1, 16],
    [-17, -16, -15, -1, 1, 15, 16, 17], [-17, -16, -15, -1, 1, 15, 16, 17]];
// Castling rights that are gone once a piece leaves or reaches a corner or a king's square.
const RIGHTS_LOST = { 112: 2, 116: 3, 119: 1, 0: 8, 4: 12, 7: 4 };

/**
 * A position the engine can search. Squares are numbered 16 × row + column with
 * row 0 at the top, so a step off the board always sets one of the bits 0x88.
 * White pieces are positive numbers, black ones negative.
 */
function createEngine(fen) {
    const board = new Int8Array(128), kings = [0, 0];               // kings: White's, Black's
    const [rows, turn, castling, passant] = fen.split(" ");
    let square = 0, side = turn === "w" ? 1 : -1, nodes = 0;
    let rights = [..."KQkq"].reduce((sum, c, i) => sum + (castling.includes(c) ? 1 << i : 0), 0);
    let ep = passant === "-" ? -1 : toIndex(passant);
    for (const c of rows) {
        if (c === "/") square += 8;
        else if (c >= "1" && c <= "8") square += Number(c);
        else {
            const type = LETTERS.indexOf(c.toLowerCase());
            board[square] = c === c.toLowerCase() ? -type : type;
            if (type === KING) kings[c === "K" ? 0 : 1] = square;
            square += 1;
        }
    }

    function toIndex(name) { return (8 - Number(name[1])) * 16 + name.charCodeAt(0) - 97; }
    const toName = (at) => String.fromCharCode(97 + (at & 7)) + (8 - (at >> 4));
    const uciOf = (m) => toName(m.from) + toName(m.to) + (m.promotion ? LETTERS[m.promotion] : "");

    /** Whether a side (1 or -1) attacks a square. */
    function attacked(at, by) {
        for (const d of [15, 17]) if (!((at + by * d) & 0x88) && board[at + by * d] === by * PAWN) return true;
        for (const d of JUMPS[KNIGHT]) if (!((at + d) & 0x88) && board[at + d] === by * KNIGHT) return true;
        for (const d of JUMPS[KING]) {
            const slider = d === 1 || d === -1 || d === 16 || d === -16 ? ROOK : BISHOP;
            for (let to = at + d, step = 1; !(to & 0x88); to += d, step++) {
                const piece = board[to] * by;
                if (piece === slider || piece === QUEEN || step === 1 && piece === KING) return true;
                if (board[to]) break;
            }
        }
        return false;
    }
    const inCheck = () => attacked(kings[side === 1 ? 0 : 1], -side);

    /** Moves that follow the rules for the pieces; whether they leave the king in check is found out by playing them. */
    function generate(capturesOnly) {
        const list = [];
        const add = (from, to, promotion = 0, special = "") => list.push({ from, to, promotion, special, taken: special === "ep" ? -side * PAWN : board[to] });
        const addPawn = (from, to) => {
            if (to >> 4 === 0 || to >> 4 === 7) for (const type of [QUEEN, KNIGHT, ROOK, BISHOP]) add(from, to, type);
            else add(from, to);
        };
        for (let from = 0; from < 120; from++) {
            if (from & 0x88) { from += 7; continue; }
            const type = board[from] * side;
            if (type <= 0) continue;
            if (type === PAWN) {
                const ahead = from - 16 * side;
                if (!board[ahead] && (!capturesOnly || ahead >> 4 === 0 || ahead >> 4 === 7)) {
                    addPawn(from, ahead);
                    if (!capturesOnly && from >> 4 === (side === 1 ? 6 : 1) && !board[ahead - 16 * side]) add(from, ahead - 16 * side, 0, "double");
                }
                for (const to of [ahead - 1, ahead + 1]) {
                    if (to & 0x88) continue;
                    if (board[to] * side < 0) addPawn(from, to);
                    else if (to === ep) add(from, to, 0, "ep");
                }
                continue;
            }
            for (const d of JUMPS[type]) {
                for (let to = from + d; !(to & 0x88); to += d) {
                    if (board[to] * side > 0) break;
                    if (board[to] || !capturesOnly) add(from, to);
                    if (board[to] || type === KNIGHT || type === KING) break;
                }
            }
            if (type === KING && !capturesOnly) {
                const [short, long] = side === 1 ? [1, 2] : [4, 8];
                if (rights & short && !board[from + 1] && !board[from + 2] && !attacked(from, -side) && !attacked(from + 1, -side)) add(from, from + 2, 0, "castle");
                if (rights & long && !board[from - 1] && !board[from - 2] && !board[from - 3] && !attacked(from, -side) && !attacked(from - 1, -side)) add(from, from - 2, 0, "castle");
            }
        }
        return list;
    }

    /** Plays a move; false (and nothing played) if it leaves the own king in check. */
    function make(m) {
        m.before = [rights, ep];
        const piece = board[m.from];
        board[m.to] = m.promotion ? side * m.promotion : piece;
        board[m.from] = 0;
        if (m.special === "ep") board[m.to + 16 * side] = 0;
        if (m.special === "castle") moveRook(m, m.to > m.from ? [m.to + 1, m.to - 1] : [m.to - 2, m.to + 1]);
        if (piece === side * KING) kings[side === 1 ? 0 : 1] = m.to;
        rights &= ~((RIGHTS_LOST[m.from] ?? 0) | (RIGHTS_LOST[m.to] ?? 0));
        ep = m.special === "double" ? m.to + 16 * side : -1;
        side = -side;
        if (!attacked(kings[side === 1 ? 1 : 0], side)) return true;
        unmake(m);
        return false;
    }
    function moveRook(m, [from, to]) { board[to] = board[from]; board[from] = 0; }

    function unmake(m) {
        side = -side;
        [rights, ep] = m.before;
        const piece = m.promotion ? side * PAWN : board[m.to];
        board[m.from] = piece;
        board[m.to] = m.special === "ep" ? 0 : m.taken;
        if (m.special === "ep") board[m.to + 16 * side] = m.taken;
        if (m.special === "castle") moveRook(m, m.to > m.from ? [m.to - 1, m.to + 1] : [m.to + 1, m.to - 2]);
        if (piece === side * KING) kings[side === 1 ? 0 : 1] = m.from;
    }

    /** The position's value for the side to move, in centipawns. */
    function evaluate() {
        let score = 0;
        const pieces = [0, 0];                                      // without pawns and kings
        for (let at = 0; at < 120; at++) {
            if (at & 0x88) { at += 7; continue; }
            const piece = board[at];
            if (!piece || piece === KING || piece === -KING) continue;
            const type = Math.abs(piece), row = piece > 0 ? at >> 4 : 7 - (at >> 4);
            const value = WORTH[type] + SQUARE_BONUS[type][row * 8 + (at & 7)];
            score += piece > 0 ? value : -value;
            if (type !== PAWN) pieces[piece > 0 ? 0 : 1] += WORTH[type];
        }
        const table = pieces[0] + pieces[1] < 2600 ? KING_IN_THE_ENDGAME : SQUARE_BONUS[KING];
        score += table[(kings[0] >> 4) * 8 + (kings[0] & 7)] - table[(7 - (kings[1] >> 4)) * 8 + (kings[1] & 7)];
        // Against a bare king: drive it to the edge and come closer, or the mate is never found.
        for (const [i, sign] of [[0, 1], [1, -1]]) {
            if (pieces[1 - i] || pieces[i] < WORTH[ROOK]) continue;
            const [own, other] = [kings[i], kings[1 - i]], row = other >> 4, column = other & 7;
            const apart = Math.max(Math.abs((own >> 4) - row), Math.abs((own & 7) - column));
            score += sign * (50 * (Math.max(3 - row, row - 4) + Math.max(3 - column, column - 4)) - 30 * apart);
        }
        return score * side;
    }

    const byGain = (a, b) => order(b) - order(a);
    const order = (m) => (m.taken ? 10 * WORTH[Math.abs(m.taken)] - WORTH[Math.abs(board[m.from])] : 0) + WORTH[m.promotion];

    /** Captures until nothing hangs any more, so that a search does not stop in the middle of an exchange. */
    function quiet(alpha, beta) {
        nodes += 1;
        const now = evaluate();
        if (now >= beta) return now;
        alpha = Math.max(alpha, now);
        for (const m of generate(true).sort(byGain)) {
            if (now + WORTH[Math.abs(m.taken)] + WORTH[m.promotion] + 150 < alpha || !make(m)) continue;
            const score = -quiet(-beta, -alpha);
            unmake(m);
            if (score >= beta) return score;
            alpha = Math.max(alpha, score);
        }
        return alpha;
    }

    function look(depth, alpha, beta, ply) {
        const check = inCheck();
        if (depth <= 0 && !check) return quiet(alpha, beta);
        nodes += 1;
        let played = false;
        for (const m of generate(false).sort(byGain)) {
            if (!make(m)) continue;
            played = true;
            const score = nodes > NODE_LIMIT ? -evaluate() : -look(depth - 1, -beta, -alpha, ply + 1);
            unmake(m);
            if (score >= beta) return score;
            alpha = Math.max(alpha, score);
        }
        return played ? alpha : check ? ply - MATE_VALUE : 0;
    }

    /** All legal moves with their score for the side to move, best first; exact for moves within `margin` of the best. */
    function search(depth, margin = 0, spare = 0) {
        let moves = generate(false).filter((m) => make(m) && (unmake(m), true)).map((m) => ({ m, score: 0 }));
        nodes = 0;
        for (let d = 1; d <= depth ? nodes < NODE_LIMIT : nodes < spare && d < MOST_DEPTH; d++) {
            let best = -Infinity;
            const found = [];
            for (const { m } of moves) {
                make(m);
                const score = -look(d - 1, -Infinity, -(best - margin - 1), 1);
                unmake(m);
                found.push({ m, score });
                best = Math.max(best, score);
            }
            if (nodes > NODE_LIMIT && d > 1) break;                 // not finished: the shallower result is better
            moves = found.sort((a, b) => b.score - a.score);
        }
        return moves.map(({ m, score }) => ({ uci: uciOf(m), score }));
    }

    /** The number of positions after so many moves: shows that the rules are right. */
    function count(depth) {
        if (!depth) return 1;
        let sum = 0;
        for (const m of generate(false)) if (make(m)) { sum += count(depth - 1); unmake(m); }
        return sum;
    }

    return { search, count, evaluate };
}
