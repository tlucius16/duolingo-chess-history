"use strict";

// Puzzle trainer with spaced repetition. A puzzle solved at the first try moves
// up a step and comes back later; a missed one starts again in ten minutes.
// Progress lives in this browser's localStorage, keyed by puzzle, so rebuilding
// the page with new games keeps it.
const TRAIN_KEY = "duochess-trainer-v1";
const STEP_DAYS = [0, 1, 3, 7, 16, 35, 90];
const LEARNED_STEP = 4;
const ASK_KEY = "duochess-ask-threats";     // "no": blunder puzzles start with the move, not with the threat
const DAY = 24 * 60 * 60 * 1000, RETRY = 10 * 60 * 1000;
const EARLY = 0.25;             // days: a daily session at a slightly earlier hour still finds its reviews
const REVIEWS_PER_NEW = 2;      // this many reviews, then a new puzzle
const CHOICE = 10;              // the next puzzle is drawn from this many at the front of its queue
const APART = 5;                // puzzles between two from the same game
// Kept while the page is open: the puzzle without an answer yet, the last puzzles' games, and the reviews since the last new one.
const session = { open: null, last: null, games: [], reviews: 0 };

function loadProgress() {
    try {
        const saved = JSON.parse(localStorage.getItem(TRAIN_KEY));
        if (saved?.cards && saved?.days) return { plays: {}, ...saved };
    } catch { /* unreadable or blocked: start fresh */ }
    return { cards: {}, days: {}, plays: {} };
}

function saveProgress(progress) {
    try { localStorage.setItem(TRAIN_KEY, JSON.stringify(progress)); return true; } catch { return false; }
}

const isCount = (n) => Number.isInteger(n) && n >= 0;

/** The progress in a saved file, without anything malformed; null if it is not such a file. */
function parseProgress(text) {
    let saved;
    try { saved = JSON.parse(text); } catch { return null; }
    if (saved?.app !== TRAIN_KEY || !saved.cards || !saved.days) return null;
    const cards = Object.entries(saved.cards).filter(([id, c]) => /^[0-9a-f]{12}$/.test(id) && c &&
        isCount(c.step) && c.step < STEP_DAYS.length && isCount(c.tries) && isCount(c.right) && Number.isFinite(c.due));
    const days = Object.entries(saved.days).filter(([day, d]) => /^\d{4}-\d\d-\d\d$/.test(day) && d &&
        isCount(d.tries) && isCount(d.right) && isCount(d.seen ?? 0) && isCount(d.spotted ?? 0));
    const plays = Object.entries(saved.plays ?? {}).filter(([key, p]) => /^[1-8pnbrqkPNBRQK/]+ [wb] [-KQkq]+ [-a-h36]+$/.test(key) && p &&
        isCount(p.tries) && isCount(p.right));
    return { cards: Object.fromEntries(cards), days: Object.fromEntries(days), plays: Object.fromEntries(plays) };
}

/** Adds saved progress to the current one: of each puzzle, day and played position, the record with more tries stays. */
function mergeProgress(progress, saved) {
    let changed = 0;
    for (const part of ["cards", "days", "plays"]) {
        for (const [key, record] of Object.entries(saved[part])) {
            if (record.tries <= (progress[part][key]?.tries ?? 0)) continue;
            progress[part][key] = record;
            if (part === "cards") changed += 1;
        }
    }
    return changed;
}

function dayKey(time) {
    const d = new Date(time);
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

/** How long a puzzle rests once it has reached a step; step 0 means that it was missed. */
const waitAfter = (step) => (step ? (STEP_DAYS[step] - EARLY) * DAY : RETRY);

function recordAnswer(progress, id, right, now) {
    const card = progress.cards[id] ?? { step: 0, tries: 0, right: 0 };
    card.tries += 1;
    card.right += right ? 1 : 0;
    card.step = right ? Math.min(card.step + 1, STEP_DAYS.length - 1) : 0;
    card.due = now + waitAfter(card.step);
    progress.cards[id] = card;
    const day = progress.days[dayKey(now)] ??= { tries: 0, right: 0 };
    day.tries += 1;
    day.right += right ? 1 : 0;
}

/** Whether a threat was seen before the move. It is practice for the eye, and the puzzle does not depend on it. */
function recordThreat(progress, spotted, now) {
    const day = progress.days[dayKey(now)] ??= { tries: 0, right: 0 };
    day.seen = (day.seen ?? 0) + 1;
    day.spotted = (day.spotted ?? 0) + (spotted ? 1 : 0);
}

/** Days in a row with practice, up to today (or yesterday, if today has not started). */
function streak(progress, now) {
    const d = new Date(now);
    d.setHours(12, 0, 0, 0);
    if (!progress.days[dayKey(d)]) d.setDate(d.getDate() - 1);
    let count = 0;
    while (progress.days[dayKey(d)]) { count += 1; d.setDate(d.getDate() - 1); }
    return count;
}

/**
 * The puzzles to ask: of two positions one move apart in the same game, only the first, or the one you have
 * tried already. So nothing you have practised disappears.
 */
function withoutTwins(puzzles, progress) {
    const kept = puzzles.filter((p) => progress.cards[p.id]);
    for (const p of puzzles.filter((q) => !progress.cards[q.id]).sort((a, b) => a.ply - b.ply)) {
        if (!kept.some((k) => k.game === p.game && Math.abs(k.ply - p.ply) <= 2)) kept.push(p);
    }
    return puzzles.filter((p) => kept.includes(p));
}

/**
 * The next puzzle: reviews with a new one now and then, drawn from the front of the queue so that no two
 * sessions begin alike, and not from a game that has just been used, as long as there are others.
 */
function choosePuzzle(due, fresh, random = Math.random) {
    const queues = session.reviews >= REVIEWS_PER_NEW ? [fresh, due] : [due, fresh];
    const first = (allowed) => queues.map((queue) => queue.filter(allowed)).find((queue) => queue.length);
    const choice = (first((p) => !session.games.includes(p.game)) ?? first((p) => p.id !== session.last) ?? first(() => true) ?? []).slice(0, CHOICE);
    return choice[Math.floor(random() * choice.length)] ?? null;
}

const duration = (ms) => {
    const minutes = Math.max(1, Math.round(ms / 60000));
    const days = Math.round(minutes / 1440);
    return minutes < 90 ? `${minutes} min` : minutes < 24 * 60 ? `${Math.round(minutes / 60)} hours` : `${days} day${days === 1 ? "" : "s"}`;
};

/** Whether a puzzle is new or a review, and how it went the last time: [title, details]. */
function standing(card, now) {
    if (!card) return ["New", ""];
    const ago = duration(now - (card.due - waitAfter(card.step)));
    return ["Review", ` · ${card.step ? "solved" : "missed"} ${ago} ago${card.tries > 1 ? ` · right ${card.right} of ${card.tries} times` : ""}`];
}

/** Reviews that are due (longest waiting first), then new puzzles in page order (newest games first). */
function trainingQueue(puzzles, progress, now) {
    const due = puzzles.filter((p) => progress.cards[p.id]?.due <= now)
        .sort((a, b) => progress.cards[a.id].due - progress.cards[b.id].due);
    return { due, fresh: puzzles.filter((p) => !progress.cards[p.id]) };
}

function trainView(data) {
    const progress = loadProgress();
    const board = createBoard(), bars = withBars(board);
    const side = el("div", { className: "stack" });
    const root = el("div", { className: "train" }, el("div", { className: "stack" }, bars.root,
        el("div", { className: "row" }, button("⇅ Flip", flip, "btn", "Turn the board (F)"))), side);
    let backupMessage = "";
    let theme = "", puzzle = null, answered = false, past = ["", ""];
    let line = null;        // mate in 2, after the first move: { fen, last } with the opponent's reply played
    let free = null;        // after the answer: any moves can be tried out from the puzzle's position
    let firstMoves = [];    // mate in 2: your first move and the reply
    let takeBack = null, stepOn = null, turned = false, redraw = null;
    const evaluations = new Map();      // of the puzzles' games, by game
    let ahead = new Map();              // of the positions in the puzzle's known lines, by FEN

    let puzzles = withoutTwins(data.puzzles, progress);
    const pool = () => puzzles.filter((p) => !theme || p.theme === theme);
    const isBlack = () => puzzle.fen.split(" ")[1] === "b";
    const sanOf = (uci, fen = puzzle.fen) => new Chess(fen).move(splitUci(uci)).san;
    const afterMoves = (...moves) => {
        const chess = new Chess(puzzle.fen);
        for (const uci of moves) chess.move(splitUci(uci));
        return chess;
    };

    function next() {
        const { due, fresh } = trainingQueue(pool(), progress, Date.now());
        begin(choosePuzzle(due, fresh));
        if (!puzzle) return;
        session.reviews = progress.cards[puzzle.id] ? session.reviews + 1 : 0;
        session.games = [...session.games, puzzle.game].slice(-APART);
        session.last = puzzle.id;
    }

    function begin(chosen) {
        puzzle = session.open = chosen;
        past = puzzle ? standing(progress.cards[puzzle.id], Date.now()) : ["", ""];
        answered = turned = false;
        line = free = null;
        if (puzzle) askThreat();
        else {
            place("4k3/8/8/8/8/8/8/4K3 w - - 0 1");
            renderSide(el("div", { className: "feedback good" }, el("strong", {}, "All done for now"), nextDueText()));
        }
    }

    function nextDueText() {
        const times = pool().map((p) => progress.cards[p.id]?.due).filter(Boolean);
        if (!times.length) return "There are no puzzles here yet. Play some games and run the update.";
        return `The next review is due in ${duration(Math.min(...times) - Date.now())}.`;
    }

    function button(text, onclick, className = "btn", title = "") {
        return el("button", { type: "button", className, title, onclick }, text);
    }

    function flip() {
        turned = !turned;
        redraw();
    }

    /** Shows a position; the bars stay empty until the puzzle is answered, so they give nothing away. */
    function place(fen, options = {}) {
        redraw = () => {
            const flipped = Boolean(puzzle) && isBlack() !== turned;
            board.show(fen, { ...options, flipped });
            bars.set(free ? knownEvaluation(fen) : null, { sign: puzzle && isBlack() ? -1 : 1, flipped, hidden: !free });
        };
        redraw();
    }

    function knownEvaluation(fen) {
        const game = data.games[puzzle.game];
        if (!game) return gameOver(new Chess(fen));
        if (!evaluations.has(puzzle.game)) evaluations.set(puzzle.game, gameEvaluations(game));
        const info = evaluations.get(puzzle.game).of(fen);
        // The solution was checked with a longer search than the game.
        const solved = puzzle.value && fen === afterMoves(puzzle.solution).fen() && !info?.over;
        const sign = isBlack() ? -1 : 1;
        return solved ? { cp: puzzle.value.cp * sign, mate: puzzle.value.mate * sign } : info ?? ahead.get(fen) ?? null;
    }

    /** The moves that follow one of the first moves, if they are known. */
    const nextAfter = (uci) => puzzle.lines?.[uci]?.moves.split(" ") ?? [];

    /** Both sides play their best in a known line, so all of its positions are worth as much as the first. */
    function evaluateLines() {
        ahead = new Map();
        const sign = isBlack() ? -1 : 1;
        for (const [uci, { cp, mate }] of Object.entries(puzzle.lines ?? {})) {
            const chess = afterMoves(uci);
            [null, ...nextAfter(uci)].forEach((move, i) => {
                if (move) chess.move(splitUci(move));
                const left = !mate ? null : mate > 0 ? mate - Math.floor(i / 2) : mate + Math.ceil(i / 2);
                if (!ahead.has(chess.fen())) ahead.set(chess.fen(), { cp: cp * sign, mate: left && left * sign });
            });
        }
    }

    const asksThreats = () => { try { return localStorage.getItem(ASK_KEY) !== "no"; } catch { return true; } };

    /** Before a move that avoids a blunder: which of your pieces is in danger? */
    function askThreat() {
        const chess = new Chess(puzzle.fen);
        const threats = puzzle.theme === "avoid-blunder" && asksThreats() ? threatsAgainst(chess) : null;
        if (!threats) return ask();
        const us = chess.turn(), found = threats.captures.slice(0, 3).map((c) => ({ ...c.move, square: c.target }));
        if (threats.mate) found.unshift({ ...threats.mate, square: ALL_SQUARES.find((s) => chess.get(s)?.type === "k" && chess.get(s).color === us) });
        const targets = [...threats.captures.map((c) => c.target), ...found.map((f) => f.square)];
        const nameOf = (square) => `your ${PIECE_NAMES[chess.get(square).type]} on ${square}`;
        let counted = false;

        const count = (spotted) => {
            if (!counted) { recordThreat(progress, spotted, Date.now()); saveProgress(progress); }
            counted = true;
        };
        const toMove = (title, kind) => ask(el("div", { className: `feedback ${kind}` }, el("strong", {}, title),
            [...threatLines(chess, threats), "Now find a safe move."].join(" ")), [], found.map((m) => ({ uci: toUci(m), color: "--bad" })));
        const pick = (square) => {
            const piece = chess.get(square);
            if (piece?.color !== us) return question("Click one of your own pieces.");
            const right = targets.includes(square);
            count(right);
            if (right) toMove("Well spotted", "good");
            else question(piece.type === "k" ? "No checkmate is threatened." : `Nobody can win ${nameOf(square)}.`);
        };
        const nothing = () => {
            count(!targets.length);
            if (targets.length) question("Something is in danger. What does the opponent's last move attack?");
            else toMove("Right, nothing is in danger yet", "good");
        };
        const reveal = () => { count(false); toMove(targets.length ? "This is the danger" : "Nothing is in danger yet", "bad"); };

        function question(remark = "") {
            place(puzzle.fen, { onPick: pick });
            renderSide(el("div", { className: `feedback ${remark ? "bad" : ""}` }, el("strong", {}, remark || "First: what is the threat?"),
                "Click the piece you would lose if you did nothing, or your king if checkmate is threatened."),
                [button("Nothing is in danger", nothing), button("Show me", reveal), button("Skip", () => ask())], null,
                "Look before you move: what does the opponent want to do?");
        }
        question();
    }

    function ask(feedback = null, actions = [], arrows = []) {
        place(line?.fen ?? puzzle.fen, { last: line?.last, arrows, onMove: line ? attemptMate : attempt });
        renderSide(feedback, [...actions, button("Hint", hint, "btn", "Shows which piece to move. The puzzle then comes back like a missed one."),
            button("Show the answer", giveUp)]);
    }

    /** Circles the piece to move. That is help, so the puzzle comes back like a missed one. */
    function hint() {
        const first = !answered;
        answer(false);
        const { from } = splitUci(line ? toUci(findMate(new Chess(line.fen))) : puzzle.solution);
        const piece = new Chess(line?.fen ?? puzzle.fen).get(from);
        ask(el("div", { className: "feedback" }, el("strong", {}, `Hint: look at the ${PIECE_NAMES[piece.type]} on ${from}`),
            first ? "With a hint, the puzzle comes back soon." : ""), [], [{ square: from, color: "--accent" }]);
    }

    function findMate(chess) {
        return chess.moves({ verbose: true }).find((move) => {
            chess.move(move);
            const done = chess.in_checkmate();
            chess.undo();
            return done;
        });
    }

    function answer(right) {            // only the first try counts
        if (answered) return;
        answered = true;
        session.open = null;
        recordAnswer(progress, puzzle.id, right, Date.now());
        saveProgress(progress);
    }

    function attempt(uci) {
        const right = puzzle.accepted.includes(uci);
        if (right && puzzle.theme === "mate-in-2") return firstMove(uci);
        answer(right);
        if (right) return finish(uci, "Correct!", "good");
        const reply = puzzle.theme === "avoid-blunder" ? puzzle.replies[uci] : null;
        const after = new Chess(puzzle.fen);
        const { san } = after.move(splitUci(uci));
        const why = [];
        if (uci === puzzle.played) why.push(puzzle.feedback);
        else if (after.in_stalemate()) why.push("That is stalemate: a draw.");
        else if (puzzle.theme === "mate-in-1") why.push("That is not checkmate.");
        else if (puzzle.theme === "mate-in-2") why.push("That does not force mate in two.");
        else if (puzzle.theme !== "avoid-blunder") why.push("There is a better move.");
        if (puzzle.theme === "avoid-blunder") why.push(punishment(after, puzzle.replies[uci]));
        tryAgain(san, why.join(" "), reply ? [button("See it on the board", () => showReply(uci, reply))] : []);
    }

    function tryAgain(san, why, actions = []) {
        ask(el("div", { className: "feedback bad" }, el("strong", {}, `Not ${san}`), `${why} Try again.`), actions);
    }

    /** The position after a move that is not safe, with the opponent's answer as an arrow. */
    function showReply(uci, reply) {
        const chess = afterMoves(uci);
        place(chess.fen(), { last: splitUci(uci), arrows: [{ uci: reply, color: "--bad" }] });
        renderSide(el("div", { className: "feedback bad" }, el("strong", {}, `After ${sanOf(uci)}`), punishment(chess, reply)),
            [button("Try again", () => ask(), "btn primary")]);
    }

    /** What the opponent does about a move that is not safe. */
    function punishment(after, reply) {
        if (!reply) return "It loses too much.";
        const move = after.move(splitUci(reply));
        if (after.in_checkmate()) return `It allows ${move.san}.`;
        return `The opponent answers ${move.san}${move.captured ? `, taking the ${PIECE_NAMES[move.captured]}` : ""}.`;
    }

    // Mate in 2: the opponent plays the hardest defence, then any checkmate will do.
    function firstMove(uci) {
        const chess = afterMoves(uci);
        const reply = chess.move(splitUci(puzzle.replies[uci]));
        line = { fen: chess.fen(), last: reply };
        firstMoves = [uci, puzzle.replies[uci]];
        ask(el("div", { className: "feedback good" }, el("strong", {}, `${sanOf(uci)} is right`),
            `The opponent answers ${reply.san}. Now finish it.`));
    }

    function attemptMate(uci) {
        const chess = new Chess(line.fen);
        const move = chess.move(splitUci(uci));
        answer(chess.in_checkmate());
        if (!chess.in_checkmate()) return tryAgain(move.san, "That is not checkmate.");
        show([...firstMoves, uci], "Correct!", `Checkmate in two. In the game you played ${sanOf(puzzle.played)}.`, "good");
    }

    function giveUp() {
        answer(false);
        if (puzzle.theme === "mate-in-2") {
            const moves = [puzzle.solution, puzzle.replies[puzzle.solution]];
            return show([...moves, toUci(findMate(afterMoves(...moves)))], "The answer", puzzle.answer, "bad");
        }
        finish(puzzle.solution, `The answer was ${sanOf(puzzle.solution)}`, "bad");
    }

    function finish(uci, title, kind) {
        const chess = afterMoves(uci);
        const other = uci === puzzle.solution ? ""
            : chess.in_checkmate() ? "Checkmate! "
            : puzzle.theme === "avoid-blunder" ? `That is safe. Stockfish's choice was ${sanOf(puzzle.solution)}. `
            : `Stockfish's choice was ${sanOf(puzzle.solution)}, but this wins too. `;
        show([uci], title, other ? other + `In the game you played ${sanOf(puzzle.played)}.` : puzzle.answer, kind);
    }

    /** Why the answer is good: { lines, attacks, dangers }, see explainMove. */
    function explain(moves) {
        const why = explainMove(afterMoves(...moves.slice(0, -1)).fen(), moves.at(-1), moves.length > 1 ? [] : nextAfter(moves[0])), first = afterMoves(moves[0]);
        const replies = first.moves().length, san = sanOf(moves[0]);
        if (moves.length > 1) {         // mate in 2
            why.lines.unshift(replies === 1 ? `${san} leaves only one legal move, and it allows checkmate.`
                : `After ${san} the opponent has ${replies} legal moves, and every one allows checkmate.`);
            why.dangers = [];
        }
        if (puzzle.theme === "avoid-stalemate" && replies) {
            why.lines.unshift(`The opponent still has ${replies} legal move${replies === 1 ? "" : "s"}, so it is not stalemate.`);
        }
        if (puzzle.theme === "avoid-blunder") {
            why.lines.push(`Only ${puzzle.accepted.length} of the ${new Chess(puzzle.fen).moves().length} possible moves here ${puzzle.accepted.length === 1 ? "is" : "are"} safe.`);
        }
        const [best, played] = [puzzle.solution, puzzle.played].map((uci) => knownEvaluation(afterMoves(uci).fen()));
        if (best && played && !best.mate && !best.over) {
            const [after, instead] = [best, played].map((info) => Math.round(winPercent(info, isBlack() ? -1 : 1)));
            if (after > instead) why.lines.push(`Your chance to win is ${after}% after ${sanOf(puzzle.solution)}. After ${sanOf(puzzle.played)} in the game it was ${instead}%.`);
        }
        return why;
    }

    /** The answer on the board. From here on both sides can be moved freely. */
    function show(moves, title, text, kind) {
        evaluateLines();
        const why = explain(moves);
        const known = [moves, ...Object.keys(puzzle.lines ?? {}).map((uci) => [uci, ...nextAfter(uci)])];
        known.sort((a, b) => (b[0] === moves[0]) - (a[0] === moves[0]) || b.length - a.length);
        const follow = (title, uci) => (nextAfter(uci).length ? followText(title, puzzle.fen, [uci, ...nextAfter(uci)], (ucis) => start(...ucis),
            evalText(puzzle.lines[uci], 1)) : null);
        const onwards = button("Next puzzle", next, "btn primary");
        const tried = el("div", { "aria-live": "polite" });
        const start = (...ucis) => { free = createLine(puzzle.fen).play(...ucis); update(); };
        const reply = data.games[puzzle.game]?.best[puzzle.ply] ?? puzzle.replies[puzzle.played];

        function update() {
            const played = free.moves.map(toUci), info = knownEvaluation(free.fen());
            const answered = played.join() === moves.join();
            const mine = !answered && played.length === 1 && played[0] === puzzle.played;
            const arrows = !played.length ? [...why.dangers.map((uci) => ({ uci, color: "--bad" })), { uci: puzzle.solution, color: "--accent" }]
                : answered ? why.attacks.map((uci) => ({ uci, color: "--attack" }))
                : reply && mine ? [{ uci: reply, color: "--bad" }] : [];
            const key = !played.length ? [["--accent", "Blue", "Stockfish's choice"], ...(why.dangers.length ? [["--bad", "Red", "what the opponent threatened"]] : [])]
                : answered && arrows.length ? [["--attack", "Orange", `what ${free.last().san} attacks`]]
                : arrows.length ? [["--bad", "Red", "the opponent's best answer"]] : [];
            place(free.fen(), { last: free.last(), arrows, onMove: (uci) => { free.play(uci); update(); } });
            tried.replaceChildren(
                el("p", { className: "small", id: "line" }, el("strong", {}, free.text() || "Before the move"),
                    ` · ${info ? evalText(info, isBlack() ? -1 : 1) : "not analysed"}`),
                ...(key.length ? [el("p", { className: "small muted", id: "arrows" }, ...key.flatMap(([color, name, meaning], i) =>
                    [i ? " · " : "", el("span", { className: "key", style: `color:var(${color})` }, name), `: ${meaning}`]))] : []),
                el("div", { className: "row" },
                    ...(played.length ? [button("Take back", takeBack, "btn small")] : []),
                    nextIn(known, played) ? button("Next move", stepOn, "btn small", "Go on with Stockfish's moves (right arrow key)") : null,
                    button("The answer", () => start(...(moves[0] === puzzle.solution ? moves : [puzzle.solution])), "btn small"),
                    button(`Your move: ${sanOf(puzzle.played)}`, () => start(puzzle.played), "btn small"),
                    info?.over ? null : el("a", { className: "btn small", href: playLink(free.fen(), isBlack() ? "b" : "w"),
                        title: "Play on from here against the computer" }, "Play it out")));
        }
        takeBack = () => { if (free.moves.length) { free.takeBack(); update(); } };
        stepOn = () => { const uci = nextIn(known, free.moves.map(toUci)); if (uci) { free.play(uci); update(); } };

        renderSide(el("div", { className: `feedback ${kind}` }, el("strong", {}, title), text,
            el("ul", { className: "why" }, ...why.lines.map((line) => el("li", {}, line))),
            moves.length > 1 ? null : follow("What follows", moves[0]),
            puzzle.played === moves[0] ? null : follow(`After ${sanOf(puzzle.played)} in the game`, puzzle.played)), [onwards, ...finishLinks()],
            el("div", { className: "card" }, el("h3", {}, "Look around"),
                el("p", { className: "small muted" }, "Move the pieces of either side to see what could have happened."), tried));
        start(...moves);
        onwards.focus({ preventScroll: true });
    }

    function finishLinks() {
        if (puzzle.game === undefined) return [];
        return [el("a", { className: "btn", href: `#games/${puzzle.game}/${puzzle.ply}` }, "See it in the game")];
    }

    function renderSide(feedback, actions = [], extra = null, question = puzzle?.question) {
        const parts = [];
        if (puzzle) {
            const turn = isBlack() ? "Black" : "White";
            parts.push(el("div", {},
                el("p", { className: "small", id: "standing" }, el("strong", {}, past[0]), past[1]),
                el("h2", {}, `${turn} to play`),
                el("p", {}, question),
                el("p", { className: "muted small" },
                    `${data.themes[puzzle.theme]} · ${puzzle.date || "undated"} · move ${puzzle.move} · against ${puzzle.opponent}`)));
        }
        const status = el("div", { "aria-live": "polite" });
        if (feedback) status.append(feedback);
        parts.push(status, el("div", { className: "row" }, ...actions), ...(extra ? [extra] : []), statsCard());
        side.replaceChildren(...parts);
    }

    function statsCard() {
        const now = Date.now();
        const { due, fresh } = trainingQueue(pool(), progress, now);
        const today = progress.days[dayKey(now)];
        const days = streak(progress, now);
        const select = el("select", { "aria-label": "Theme" }, el("option", { value: "" }, "All themes"),
            ...Object.entries(data.themes).map(([key, title]) => el("option", { value: key }, title)));
        select.value = theme;
        select.addEventListener("change", () => { theme = select.value; next(); });

        const body = el("tbody");
        for (const [key, title] of Object.entries(data.themes)) {
            const all = puzzles.filter((p) => p.theme === key);
            const cards = all.map((p) => progress.cards[p.id]).filter(Boolean);
            const tries = cards.reduce((n, c) => n + c.tries, 0), right = cards.reduce((n, c) => n + c.right, 0);
            const solved = cards.filter((c) => c.right > 0).length;
            const learned = cards.filter((c) => c.step >= LEARNED_STEP).length;
            body.append(el("tr", {}, el("td", {}, title),
                el("td", { className: "num" }, tries ? `${Math.round(100 * right / tries)}%` : "–"),
                el("td", { className: "num" }, `${solved} / ${all.length}`),
                el("td", { className: "num" }, `${learned} / ${all.length}`)));
        }
        return el("div", { className: "stack" }, el("div", { className: "card stack" },
            el("div", { className: "row" }, select,
                el("span", { className: "small", id: "queue" }, `${due.length} to review · ${fresh.length} new`)),
            el("p", { className: "small", id: "today" },
                today?.tries ? `Today: ${today.right} of ${today.tries} right at the first try. ` : "No puzzles yet today. ",
                today?.seen ? `Threats spotted: ${today.spotted} of ${today.seen}. ` : "",
                days ? `Streak: ${days} day${days === 1 ? "" : "s"}.` : ""),
            data.themes["avoid-blunder"] ? askSetting() : null,
            el("table", { id: "themes" }, el("thead", {}, el("tr", {}, el("th", {}, "Theme"),
                el("th", { className: "num" }, "First try"), el("th", { className: "num" }, "Solved"),
                el("th", { className: "num" }, "Learned"))), body),
            el("p", { className: "small muted" }, "Solved: right at the first try at least once. ",
                `Learned: right at the first try ${LEARNED_STEP} times in a row, with days in between.`)),
            backupRow());
    }

    function askSetting() {
        const box = el("input", { type: "checkbox", checked: asksThreats() });
        box.addEventListener("change", () => { try { localStorage.setItem(ASK_KEY, box.checked ? "yes" : "no"); } catch { /* asked again next time */ } });
        return el("label", { className: "tick small" }, box, "Before avoiding a blunder, ask for the threat");
    }

    function backupRow() {
        const status = el("span", { className: "small muted", id: "backup", role: "status" }, backupMessage);
        const file = el("input", { type: "file", accept: ".json,application/json", hidden: true });
        file.addEventListener("change", async () => {
            const saved = file.files[0] && parseProgress(await file.files[0].text());
            file.value = "";
            if (!saved) { status.textContent = "That is not a saved progress file."; return; }
            const changed = mergeProgress(progress, saved);
            const kept = saveProgress(progress);
            backupMessage = `Loaded: ${changed} puzzle${changed === 1 ? "" : "s"} updated.` +
                (kept ? "" : " This browser does not let the page keep it.");
            puzzles = withoutTwins(data.puzzles, progress);
            next();
            backupMessage = "";
        });
        return el("div", { className: "row" },
            el("button", { type: "button", className: "btn small", onclick: () => {
                const text = JSON.stringify({ app: TRAIN_KEY, ...progress });
                const url = URL.createObjectURL(new Blob([text], { type: "application/json" }));
                el("a", { href: url, download: `chess-progress-${dayKey(Date.now())}.json` }).click();
                setTimeout(() => URL.revokeObjectURL(url), 1000);
                status.textContent = "Saved to your downloads.";
            } }, "Save progress"),
            el("button", { type: "button", className: "btn small", onclick: () => file.click() }, "Load progress"),
            file, status);
    }

    function onKey(event) {
        if (event.target.closest?.("input, select") || event.altKey || event.ctrlKey || event.metaKey) return;
        if (event.key === "f") flip();
        else if (event.key === "ArrowLeft" && free) takeBack();
        else if (event.key === "ArrowRight" && free) stepOn();
        else return;
        event.preventDefault();
    }
    document.addEventListener("keydown", onKey);
    if (puzzles.includes(session.open)) begin(session.open);        // back from another tab
    else next();
    return { root, close: () => document.removeEventListener("keydown", onKey) };
}
