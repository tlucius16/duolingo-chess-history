"use strict";

// Play against the computer in engine.js: a new game, or any position from the
// trainer and the games. Games you were winning but did not win are listed, to
// finish them this time. The address holds the position, #play/<fen>/<w or b>.
const PLAY_KEY = "duochess-play";
const THINKING_TIME = 350;      // ms before the computer moves, so that you can follow
const START_FEN = new Chess().fen();

/** The address for playing on from a position, with your colour. */
const playLink = (fen, you) => `#play/${fen.replaceAll("/", "_").replaceAll(" ", ".")}/${you}`;

/** The position in such an address, with a fresh fifty-move count; null if it is not one. */
function readPosition(text) {
    const parts = decodeURIComponent(text).replaceAll("_", "/").replaceAll(".", " ").split(" ");
    const kings = parts[0].replace(/[^kK]/g, "");
    if (!["kK", "Kk"].includes(kings) || !new Chess().validate_fen(parts.join(" ")).valid) return null;
    return [...parts.slice(0, 4), "0", parts[5]].join(" ");
}

function playSettings() {
    let saved = null;
    try { saved = JSON.parse(localStorage.getItem(PLAY_KEY)); } catch { /* unreadable or blocked */ }
    return { level: Object.hasOwn(LEVELS, saved?.level ?? "") ? saved.level : "normal", warn: saved?.warn !== false };
}

function savePlaySettings(settings) {
    try { localStorage.setItem(PLAY_KEY, JSON.stringify(settings)); } catch { /* asked again next time */ }
}

/** One finished try at a position. It counts as won only without help. */
function recordPlay(progress, fen, won) {
    const play = progress.plays[positionKey(new Chess(fen))] ??= { tries: 0, right: 0 };
    play.tries += 1;
    play.right += won ? 1 : 0;
}

/** How a game has ended: { winner: "w", "b" or null, text }; null while it goes on. `keys` are its positions so far. */
function endOfGame(fen, keys) {
    const chess = new Chess(fen), over = gameOver(chess)?.over;
    if (over === "checkmate") return { winner: otherSide(chess.turn()), text: "Checkmate" };
    if (over === "stalemate") return { winner: null, text: "Stalemate: the side to move has no legal move" };
    if (over) return { winner: null, text: "Neither side has enough pieces left for checkmate" };
    if (keys.filter((key) => key === keys.at(-1)).length > 2) return { winner: null, text: "The same position came up three times" };
    if (Number(fen.split(" ")[4]) >= 100) return { winner: null, text: "Fifty moves without a capture or a pawn move" };
    return null;
}

let openGame = null;            // the game being played, kept while you look at another tab: { address, moves, helped }

function playView(data, place, color) {
    const start = place && ["w", "b"].includes(color) ? readPosition(place) : null;
    return start ? gameAgainstComputer(data, start, color) : playList(data);
}

function levelSelect(settings) {
    const select = el("select", { "aria-label": "Level" }, ...Object.entries(LEVELS).map(([key, { title }]) => el("option", { value: key }, title)));
    select.value = settings.level;
    select.addEventListener("change", () => { settings.level = select.value; savePlaySettings(settings); });
    return select;
}

const playButton = (text, onclick, className = "btn") => el("button", { type: "button", className, onclick }, text);

/** Starts a game from its beginning, also if it was open before. */
function startPlaying(fen, you) {
    openGame = null;
    location.hash = playLink(fen, you);
}

function playList(data) {
    const { plays } = loadProgress();
    const rows = data.unfinished.map(({ game: index, ply, fen }) => {
        const game = data.games[index], play = plays[positionKey(new Chess(fen))];
        const value = evalText({ cp: game.evals[ply], mate: game.mate[ply] }, game.color === "w" ? 1 : -1);
        const state = play?.right ? "✓ Won" : play ? `Tried ${play.tries === 1 ? "once" : `${play.tries} times`}` : "–";
        return el("tr", {}, el("td", {}, game.date || "undated"), el("td", {}, `${RESULTS[game.result]} against ${game.opponent}`),
            el("td", {}, `${value}, move ${Math.floor(ply / 2) + 1}`), el("td", {}, state),
            el("td", { className: "num" }, playButton("Play", () => startPlaying(fen, game.color), "btn small")));
    });
    const won = data.unfinished.filter(({ fen }) => plays[positionKey(new Chess(fen))]?.right).length;
    return { root: el("div", { className: "stack play-list" },
        el("div", { className: "card stack" }, el("h2", {}, "Play against the computer"),
            el("p", { className: "muted" }, "It is built into this page. Easy overlooks a lot, Normal makes about as many mistakes as a casual player, ",
                "and Strong thinks two moves ahead. None of them comes close to Stockfish."),
            el("div", { className: "row" }, levelSelect(playSettings()), playButton("Play White", () => startPlaying(START_FEN, "w")),
                playButton("Play Black", () => startPlaying(START_FEN, "b")),
                openGame ? el("a", { className: "btn primary", href: openGame.address }, "Go on with your game") : null)),
        el("div", { className: "card scroll" }, el("h2", {}, "Finish what you started"),
            rows.length ? el("p", { className: "muted", id: "unfinished" }, `You were winning ${rows.length === 1 ? "this game" : `these ${rows.length} games`} and did not win. `,
                `Take over where you last had a winning position. Won so far: ${won} of ${rows.length}.`)
                : el("p", { className: "muted" }, "There is no game that you were clearly winning and did not win."),
            rows.length ? el("table", {}, el("thead", {}, el("tr", {}, ...["Date", "Game", "You had", "This time", ""].map((title) => el("th", {}, title)))),
                el("tbody", {}, ...rows)) : null)) };
}

function gameAgainstComputer(data, start, you) {
    const address = playLink(start, you), settings = playSettings();
    const positionOf = (fen) => positionKey(new Chess(fen));
    const source = data.unfinished.find(({ game, fen }) => data.games[game].color === you && positionOf(fen) === positionOf(start));
    const board = createBoard(), side = el("div", { className: "stack" });
    let line, keys, helped, end, timer = null;
    let turned = false, doubt = null, threats = null;       // doubt: a move that gives something away, not played yet

    const isYourTurn = () => line.fen().split(" ")[1] === you;
    const yourMoves = () => line.moves.filter((move) => move.color === you).length;

    function begin(moves = [], withHelp = false) {
        clearTimeout(timer);
        line = createLine(start);
        keys = [positionOf(start)];
        helped = withHelp;
        for (const uci of moves) add(uci);
        next();
    }

    function add(uci) {
        line.play(uci);
        keys.push(positionOf(line.fen()));
    }

    /** After every change: the end of the game, the computer's move, or yours. */
    function next() {
        doubt = threats = null;
        end = endOfGame(line.fen(), keys);
        openGame = end || !yourMoves() ? null : { address, moves: line.moves.map(toUci), helped };
        render();
        if (end || isYourTurn()) return;
        timer = setTimeout(() => {
            add(computerMove(line.fen(), settings.level));
            finish();
        }, THINKING_TIME);
    }

    /** Goes on after a move; the end of a game from the list is kept with the progress. */
    function finish() {
        const over = endOfGame(line.fen(), keys);
        if (over && source) {
            const progress = loadProgress();
            recordPlay(progress, start, over.winner === you && !helped);
            saveProgress(progress);
        }
        next();
    }

    function tryMove(uci) {
        const danger = settings.warn && doubt?.uci !== uci ? givesAway(line.fen(), uci) : null;
        if (danger) {
            doubt = { uci, ...danger };
            threats = null;
            return render();
        }
        if (doubt && doubt.uci !== uci) helped = true;
        add(uci);
        finish();
    }

    /** Back to your last decision. */
    function takeBack() {
        if (!yourMoves()) return;
        clearTimeout(timer);
        helped = true;
        do { line.takeBack(); keys.pop(); } while (!isYourTurn());
        next();
    }

    function showThreats() {
        const chess = new Chess(line.fen()), found = threatsAgainst(chess);
        doubt = null;
        threats = { lines: found ? threatLines(chess, found) : ["You are in check. That comes first."],
            moves: found ? [...(found.mate ? [found.mate] : []), ...found.captures.slice(0, 3).map((c) => c.move)] : [] };
        helped = true;
        render();
    }

    const flip = () => { turned = !turned; render(); };

    function render() {
        const live = !end && isYourTurn();
        const arrows = (doubt ? [doubt.reply].filter(Boolean) : threats?.moves ?? []).map((move) => ({ uci: toUci(move), color: "--bad" }));
        board.show(line.fen(), { flipped: (you === "b") !== turned, last: line.last(), arrows, ...(live ? { onMove: tryMove } : {}) });
        takeBackButton.disabled = !yourMoves();
        threatButton.disabled = !live;
        const ahead = lead(new Chess(line.fen()), you);
        side.replaceChildren(
            el("div", {}, el("h2", {}, `You play ${you === "w" ? "White" : "Black"}`),
                source ? el("p", { className: "muted small" }, `From ${data.games[source.game].date || "an undated game"} against ${data.games[source.game].opponent}. You were winning here.`) : null),
            el("div", { "aria-live": "polite", id: "status" }, message()),
            el("div", { className: "card" },
                el("p", { className: "small", id: "line" }, line.text() || "No moves yet."),
                el("p", { className: "small muted", id: "material" }, ahead ? `Pieces: you are ${points(Math.abs(ahead))} ${ahead > 0 ? "ahead" : "behind"}.` : "Pieces: even.")),
            el("div", { className: "row" }, levelSelect(settings), playButton("Start again", () => begin()), el("a", { className: "btn", href: "#play" }, "Other games")),
            warnSetting());
    }

    function message() {
        const box = (kind, title, ...more) => el("div", { className: `feedback ${kind}` }, el("strong", {}, title), ...more);
        if (end) {
            const won = end.winner === you, title = won ? "You won!" : end.winner ? "The computer won" : "A draw";
            const advice = won ? helped && source ? " You had some help. Win it without, and it counts." : ""
                : " Take back to the moment where it went wrong, or start again.";
            const others = data.unfinished.filter((u) => u !== source && !loadProgress().plays[positionOf(u.fen)]?.right);
            const after = source && others.find((u) => data.unfinished.indexOf(u) > data.unfinished.indexOf(source)) || others[0];
            return el("div", { className: "stack" }, box(won ? "good" : "bad", title, `${end.text}.${advice}`),
                source ? el("div", { className: "row" },
                    after ? playButton("Next position", () => startPlaying(after.fen, data.games[after.game].color), won ? "btn primary" : "btn") : null,
                    el("a", { className: "btn", href: `#games/${source.game}/${source.ply}` }, "See it in the game")) : null);
        }
        if (doubt) {
            const san = new Chess(line.fen()).move(splitUci(doubt.uci)).san;
            return el("div", { className: "stack" }, box("bad", `Careful with ${san}`, `${doubt.text} Choose another move, or play it if you mean it.`),
                el("div", { className: "row" }, playButton(`Play ${san} anyway`, () => tryMove(doubt.uci))));
        }
        if (threats) return box(threats.moves.length ? "bad" : "", threats.moves.length ? "This is threatened" : "Your move", threats.lines.join(" ") || "Nothing is threatened at once.");
        if (!isYourTurn()) return box("", "The computer is thinking…");
        const last = line.last();
        return box("", "Your move", last ? `The computer played ${last.san}.` : source ? "Win it this time." : "Move a piece to begin.");
    }

    function warnSetting() {
        const input = el("input", { type: "checkbox", checked: settings.warn });
        input.addEventListener("change", () => { settings.warn = input.checked; savePlaySettings(settings); });
        return el("label", { className: "tick small" }, input, "Warn me before I give something away");
    }

    const takeBackButton = playButton("Take back", takeBack), threatButton = playButton("What is threatened?", showThreats);
    const root = el("div", { className: "train" }, el("div", { className: "stack" }, el("div", { className: "board-area" }, board.root),
        el("div", { className: "row" }, takeBackButton, threatButton, playButton("⇅ Flip", flip))), side);

    function onKey(event) {
        if (event.target.closest?.("input, select") || event.altKey || event.ctrlKey || event.metaKey) return;
        if (event.key === "f") flip();
        else if (event.key === "ArrowLeft") takeBack();
        else return;
        event.preventDefault();
    }
    document.addEventListener("keydown", onKey);
    if (openGame?.address === address) begin(openGame.moves, openGame.helped);
    else begin();
    return { root, close: () => { clearTimeout(timer); document.removeEventListener("keydown", onKey); } };
}
