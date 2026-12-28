"use strict";

// Game review: replay a game with Stockfish's evaluation. Evaluations are shown
// from your side everywhere: + is good for you.
const RESULTS = { win: "Won", draw: "Drawn", loss: "Lost" };
const KEY_MOMENTS = 6;
const RECENT_GAMES = 20;

const percentText = (value) => (value === null ? "–" : `${value.toFixed(1)}%`);

function reviewView(data, gameArg, plyArg) {
    if (gameArg === undefined || !data.games[Number(gameArg)]) return gameListView(data);
    return gameView(data, Number(gameArg), Number(plyArg) || 0);
}

function gameTitle(game) {
    return `${RESULTS[game.result]} as ${game.color === "w" ? "White" : "Black"} against ${game.opponent}`;
}

/** The symbol of a label, coloured by its group. The name is always next to it or in a tooltip. */
function labelSymbol(label) {
    return el("b", { className: `sym ${label.group}`, "aria-hidden": "true" }, label.symbol);
}

const isMine = (game, ply) => (ply % 2 === 1) === (game.color === "w");       // ply 1 is White's first move

/** How many moves of one side got each label, in the order of data.labels. */
function countLabels(data, game, ofPlayer) {
    const counts = data.labels.map(() => 0);
    game.labels.forEach((label, i) => { if (isMine(game, i + 1) === ofPlayer) counts[label] += 1; });
    return counts;
}

function countCells(counts) {
    return counts.map((n) => el("td", { className: n ? "num" : "num zero" }, String(n)));
}

function gameListView(data) {
    const counts = data.games.map((game) => countLabels(data, game, true));
    const result = el("select", { "aria-label": "Result" }, el("option", { value: "" }, "All results"),
        ...Object.entries(RESULTS).map(([value, title]) => el("option", { value }, title)));
    const search = el("input", { type: "search", placeholder: "Opponent or opening", "aria-label": "Opponent or opening" });
    const count = el("span", { className: "small muted" });
    const totals = el("tr", { className: "totals" });
    const body = el("tbody"), stats = el("div");

    function update() {
        const words = search.value.toLowerCase().split(/\s+/).filter(Boolean);
        const shown = data.games.map((game, index) => ({ game, index })).filter(({ game }) =>
            (!result.value || game.result === result.value) &&
            words.every((w) => `${game.opponent} ${game.opening}`.toLowerCase().includes(w)));
        count.textContent = `${shown.length} game${shown.length === 1 ? "" : "s"}`;
        stats.replaceChildren(accuracyCard(shown));
        const average = mean(shown.map(({ game }) => game.accuracy[0]));
        const sum = data.labels.map((_, i) => shown.reduce((n, { index }) => n + counts[index][i], 0));
        totals.replaceChildren(el("th", { colSpan: 4, scope: "row" }, "Your moves in these games"), el("th", { className: "wide" }),
            el("th", { className: "num", title: "Average of these games" }, percentText(average)), el("th"),
            ...countCells(sum));
        body.replaceChildren(...shown.map(({ game, index }) => el("tr", {},
            el("td", {}, el("a", { href: `#games/${index}` }, game.date || "undated")),
            el("td", {}, RESULTS[game.result]),
            el("td", {}, game.color === "w" ? "White" : "Black"),
            el("td", {}, game.opponent),
            el("td", { className: "wide" }, game.opening),
            el("td", { className: "num" }, percentText(game.accuracy[0])),
            el("td", { className: "num" }, game.acpl === null ? "–" : String(game.acpl)),
            ...countCells(counts[index]))));
    }
    result.addEventListener("change", update);
    search.addEventListener("input", update);
    update();
    return { root: el("div", { className: "stack game-list" },
        el("div", { className: "row" }, result, search, count), stats,
        el("div", { className: "card scroll" }, el("table", {},
            el("thead", {}, el("tr", {}, ...["Date", "Result", "You", "Opponent"].map((t) => el("th", {}, t)),
                el("th", { className: "wide" }, "Opening"),
                el("th", { className: "num", title: "Your accuracy, from 0 to 100, as lichess computes it" }, "Accuracy"),
                el("th", { className: "num", title: "Average centipawn loss per move: lower is better" }, "Avg. loss"),
                ...data.labels.map((label) => el("th", { className: "num label", title: label.about },
                    labelSymbol(label), label.title))), totals),
            body))) };
}

const mean = (values) => {
    const known = values.filter((v) => v !== null);
    return known.length ? known.reduce((sum, v) => sum + v, 0) / known.length : null;
};

/** Accuracy in the games shown: averages for both sides, and how yours developed. */
function accuracyCard(shown) {
    const games = shown.map(({ game }) => game).filter((game) => game.accuracy[0] !== null);
    if (!games.length) return "";
    const rows = [
        ["All games", games], ["As White", games.filter((g) => g.color === "w")], ["As Black", games.filter((g) => g.color === "b")],
        ...(games.length > RECENT_GAMES ? [[`Last ${RECENT_GAMES} games`, games.slice(0, RECENT_GAMES)]] : []),
        ...["Opening", "Middlegame", "Endgame"].map((name, i) => [name, games, (game) => game.phases[i]]),
    ];
    return el("div", { className: "card accuracy" },
        el("table", {}, el("thead", {}, el("tr", {}, el("th", {}, el("h3", {}, "Accuracy per game")),
            el("th", { className: "num" }, "You"), el("th", { className: "num" }, "Opponents"))),
            el("tbody", {}, ...rows.map(([name, among, pick = (game) => game.accuracy], i) => el("tr", { className: i ? "" : "totals" },
                el("td", {}, name), ...[0, 1].map((side) =>
                    el("td", { className: "num" }, percentText(mean(among.map((game) => pick(game)[side]))))))))),
        el("div", {}, games.length > 1 ? accuracyGraph(shown.filter(({ game }) => game.accuracy[0] !== null).reverse()) : null,
            el("p", { className: "small muted" }, "100% means that no move made the position worse. In a decided position hardly any move does, ",
                "so compare a phase with your opponents, not with another phase.")));
}

function gameView(data, index, startPly) {
    const game = data.games[index];
    const mine = (ply) => isMine(game, ply);
    const labelOf = (ply) => data.labels[game.labels[ply - 1]];
    const isCostly = (ply) => labelOf(ply).group === "costly";
    const sign = game.color === "w" ? 1 : -1;
    const total = game.uci.length;

    // Position k is the one after k moves.
    const positions = [];
    const chess = new Chess();
    positions.push(chess.fen());
    for (const uci of game.uci) { chess.move(splitUci(uci)); positions.push(chess.fen()); }

    const evaluations = gameEvaluations(game);
    const textAt = (k) => evalText(evaluations.of(positions[k]), sign);
    const moveText = (ply) => `${Math.ceil(ply / 2)}${ply % 2 ? "." : "…"} ${game.san[ply - 1]}`;
    const sanAt = (k, uci) => new Chess(positions[k]).move(splitUci(uci)).san;
    const loss = (ply) => sign * (winningChances(game.evals[ply - 1]) - winningChances(game.evals[ply]));

    const board = createBoard(), bars = withBars(board);
    const caption = el("div", { "aria-live": "polite" });
    const moveButtons = [];
    let ply = -1;
    let line = null;            // moves tried out from the position after `ply` moves
    let home = 0;               // the ply to return to from there
    let quiz = null;            // the ply of the move to improve; its answer is not shown
    let turned = false;
    let reasonsOpen = false;    // "Why …?" stays open or closed from move to move

    const graph = evalGraph({
        values: game.evals.map((cp) => winningChances(cp * sign)),
        marks: game.labels.flatMap((_, i) => (isCostly(i + 1) && mine(i + 1) ? [i + 1] : [])),
        label: (k) => [textAt(k), k ? moveText(k) : "Start"],
        onPick: (k) => go(k),
    });

    function go(k, replace = true) {
        k = Math.max(0, Math.min(total, k));
        if (k === ply && !line && !quiz) return;
        line = quiz = null;
        ply = k;
        render();
        if (replace) history.replaceState(null, "", `#games/${index}/${k}`);
    }

    /** Every move on the board: the one from the game goes on in it, any other starts a line of your own. */
    function tryMove(uci) {
        if (!line && !quiz && uci === game.uci[ply]) return go(ply + 1);
        if (!line) { home = ply; line = createLine(positions[ply]); }
        line.play(uci);
        render();
    }

    /** Plays a suggested move, or several, from the position after k moves. */
    function playFrom(k, uci, ...next) {
        if (uci === game.uci[k] && !next.length) return go(k + 1);
        home = ply;
        quiz = null;
        ply = k;
        line = createLine(positions[k]).play(uci, ...next);
        render();
    }

    /** The next move of Stockfish's line, while you follow it. */
    const nextMove = () => (line && game.best[ply] ? nextIn([bestLine(ply + 1)], line.moves.map(toUci)) : null);
    const bestLine = (k) => [game.best[k - 1], ...(game.lines?.[k]?.split(" ") ?? [])];

    function takeBack() {
        line.takeBack();
        if (line.moves.length) return render();
        line = null;
        render();
    }

    const backToGame = () => go(quiz ?? home);

    function askFor(k) {            // "find a better move": the position before move k, without any hint
        line = null;
        quiz = k;
        ply = k - 1;
        render();
    }

    const back = () => (line ? takeBack() : go(ply - 1));
    const forward = () => {
        if (!line) return go(ply + 1);
        const uci = nextMove();
        if (uci) tryMove(uci);
    };
    const flip = () => { turned = !turned; render(); };

    function render() {
        const fen = line ? line.fen() : positions[ply];
        const flipped = (game.color === "b") !== turned;
        const played = line ? line.last() : ply ? splitUci(game.uci[ply - 1]) : null;
        board.show(fen, { flipped, last: played, arrows: line || quiz ? [] : arrowsAt(ply), onMove: tryMove });
        bars.set(evaluations.of(fen), { sign, flipped, hidden: Boolean(quiz && !line) });
        graph.select(ply);
        moveButtons.forEach((b, i) => b.toggleAttribute("aria-current", i + 1 === ply && !quiz));
        const current = moveButtons[ply - 1];
        moves.scrollTop = current ? current.offsetTop - moves.clientHeight / 2 : 0;
        for (const button of backward) button.disabled = !ply && !line;
        for (const button of onward) button.disabled = ply === total || Boolean(line);
        if (nextMove()) onward[0].disabled = false;
        playHere.href = playLink(fen, game.color);
        playHere.hidden = Boolean(quiz || evaluations.of(fen)?.over);
        caption.replaceChildren(quiz ? quizText() : line ? lineText() : describe(ply));
    }

    /** What Stockfish would have played instead of move k, if that is worth showing. */
    const betterThan = (k) => {
        const best = k > 0 ? game.best[k - 1] : null;
        return best && best !== game.uci[k - 1] && !data.nothingToImprove.includes(labelOf(k).id) ? best : null;
    };
    /** The answer to a flawed move k: Stockfish's rating of the move rests on it. */
    const replyTo = (k) => (k > 0 && ["weak", "costly"].includes(labelOf(k).group) ? game.best[k] ?? null : null);

    function arrowsAt(k) {
        const better = betterThan(k), reply = replyTo(k);
        return [...(better ? [{ uci: better, color: "--accent" }] : []), ...(reply ? [{ uci: reply, color: "--bad" }] : [])];
    }

    function describe(k) {
        if (!k) {
            return el("div", {}, el("p", {}, el("strong", {}, "Start of the game"), ` · ${textAt(0)}`),
                el("p", { className: "muted small" }, "Play any move on the board to try it out, for either side. ",
                    "Right-click and drag to draw an arrow."));
        }
        const label = labelOf(k), better = betterThan(k), reply = replyTo(k);
        const text = [labelSymbol(label), ` ${mine(k) ? "Your" : "Their"} move: `, el("strong", {}, label.title),
            reply ? `, from ${textAt(k - 1)} to ${textAt(k)}.` : `. ${label.about}.`];
        if (better) text.push(" Stockfish preferred ", moveLink(sanAt(k - 1, better), () => playFrom(k - 1, better)), " (blue arrow).");
        if (reply) {
            const missed = reply !== game.uci[k] && isCostly(k + 1);
            text.push(" The best reply is ", moveLink(sanAt(k, reply), () => playFrom(k, reply)), " (red arrow)",
                missed ? `, but ${mine(k) ? "your opponent" : "you"} missed it.` : ".");
        }
        const said = el("p", {}, el("strong", {}, moveText(k)), ` · ${textAt(k)}`, el("br"), ...text);
        return better && mine(k) ? el("div", {}, said, reasons(k, better)) : said;
    }

    /** Why a move would have been good for you before move k, folded up until you ask. */
    function reasons(k, uci) {
        const box = el("details", { className: "reasons small", open: reasonsOpen }, el("summary", {}, `Why ${sanAt(k - 1, uci)}?`), whyList(k, uci));
        box.addEventListener("toggle", () => { reasonsOpen = box.open; });
        return box;
    }

    function whyList(k, uci) {
        const answer = data.puzzles.find((p) => p.game === index && p.ply === k)?.lines?.[uci];
        const next = uci === game.best[k - 1] && game.lines?.[k] ? bestLine(k).slice(1) : answer?.moves.split(" ") ?? [];
        return el("div", {}, el("ul", { className: "why" }, ...explainMove(positions[k - 1], uci, next).lines.map((line) => el("li", {}, line))),
            next.length ? followText("What follows", positions[k - 1], [uci, ...next], (ucis) => playFrom(k - 1, ...ucis)) : null);
    }

    const smallButton = (text, onclick, title = "") => el("button", { type: "button", className: "btn small", title, onclick }, text);

    function lineText() {
        const info = evaluations.of(line.fen()), best = game.best[ply];
        const first = line.moves[0], suggestion = [];
        if (best && toUci(first) === best) suggestion.push(`${first.san} is Stockfish's choice here.`);
        else if (best) suggestion.push("Stockfish's choice here was ", moveLink(sanAt(ply, best), () => { line = null; playFrom(ply, best); }), ".");
        return el("div", { className: "feedback" }, el("strong", {}, "Trying out"),
            el("p", {}, line.text(), info ? ` · ${evalText(info, sign)}` : " · not analysed", el("br"), ...suggestion),
            el("div", { className: "row" }, smallButton("Take back", takeBack), nextMove() ? smallButton("Next move", forward, "Go on with Stockfish's moves (right arrow key)") : null,
                smallButton("Back to the game", backToGame, "Escape")));
    }

    function quizText() {
        const k = quiz, title = `Find a better move than ${moveText(k)}`;
        const next = worst[worst.indexOf(k) + 1];
        const leave = smallButton(next ? "Stop" : "Done", backToGame, "Escape");
        const onwards = next ? [smallButton("Next one", () => askFor(next))] : [];
        if (!line) {
            return el("div", { className: "feedback" }, el("strong", {}, title),
                el("p", {}, `${game.color === "b" ? "Black" : "White"} to play. Move ${worst.indexOf(k) + 1} of ${worst.length} to improve.`),
                el("div", { className: "row" }, smallButton("Show the answer", () => { line = createLine(positions[ply]).play(game.best[ply]); render(); }),
                    ...onwards, leave));
        }
        const first = line.moves[0], uci = toUci(first), best = game.best[k - 1];
        const accepted = data.puzzles.find((p) => p.game === index && p.ply === k)?.accepted ?? [];
        const good = uci === best || accepted.includes(uci);
        const verdict = uci === best ? `${first.san} is Stockfish's choice` : good ? `${first.san} is good too`
            : uci === game.uci[k - 1] ? `${first.san} is what you played` : `${first.san} is not Stockfish's choice`;
        const info = evaluations.of(line.fen());
        const more = good ? `In the game you played ${game.san[k - 1]}, from ${textAt(k - 1)} to ${textAt(k)}.` : "Take it back and try again.";
        return el("div", { className: `feedback ${good ? "good" : "bad"}` }, el("strong", {}, verdict),
            el("p", {}, more, line.moves.length > 1 || !info ? null : ` This position: ${evalText(info, sign)}.`,
                line.moves.length > 1 ? el("span", {}, el("br"), line.text(), info ? ` · ${evalText(info, sign)}` : " · not analysed") : null),
            good ? whyList(k, uci) : null,
            el("div", { className: "row" }, smallButton("Take back", takeBack), ...onwards, leave));
    }

    const moves = el("ol", { className: "moves card", "aria-label": "Moves" });
    for (let i = 0; i < total; i += 2) {
        const pair = el("li");
        for (const p of [i + 1, i + 2]) {
            if (p > total) break;
            const button = el("button", { type: "button", onclick: () => go(p), title: labelOf(p).title },
                game.san[p - 1], labelSymbol(labelOf(p)));
            moveButtons.push(button);
            pair.append(button);
        }
        moves.append(pair);
    }

    const worst = Array.from({ length: total }, (_, i) => i + 1)
        .filter((p) => mine(p) && isCostly(p))
        .sort((a, b) => loss(b) - loss(a)).slice(0, KEY_MOMENTS).sort((a, b) => a - b);
    const moments = el("div", {}, el("h3", {}, "Your costliest moves"),
        worst.length ? el("div", { className: "row" }, ...worst.map((p) =>
            el("button", { type: "button", className: "btn small", onclick: () => go(p) },
                moveText(p), labelSymbol(labelOf(p)))),
            el("button", { type: "button", className: "btn small primary", onclick: () => askFor(worst[0]) }, "Find better moves"))
            : el("p", { className: "muted" }, "No misses, mistakes or blunders in this game."));

    const [yours, others] = [true, false].map((ofPlayer) => countLabels(data, game, ofPlayer));
    const summary = el("table", { className: "summary" },
        el("thead", {}, el("tr", {}, el("th", {}, "Moves"), el("th", { className: "num" }, "You"),
            el("th", { className: "num" }, "Opponent"))),
        el("tbody", {}, el("tr", { className: "totals", title: "From 0 to 100, as lichess computes it" }, el("td", {}, "Accuracy"),
            ...game.accuracy.map((value) => el("td", { className: "num" }, percentText(value)))),
        ...data.labels.map((label, i) => el("tr", { title: label.about },
            el("td", {}, labelSymbol(label), label.title), ...countCells([yours[i], others[i]])))));

    const step = (label, title, onclick) => el("button", { type: "button", className: "btn", title, "aria-label": title, onclick }, label);
    const backward = [step("⏮", "First position", () => go(0)), step("◀", "Previous move, or take back", back)];
    const onward = [step("▶", "Next move", forward), step("⏭", "Last position", () => go(total))];
    const playHere = el("a", { className: "btn", title: "Play on from here against the computer" }, "Play from here");
    const root = el("div", { className: "review" },
        el("div", { className: "stack" },
            el("div", {}, el("h2", {}, gameTitle(game)),
                el("p", { className: "muted small" },
                    [game.date, game.opening, game.end].filter(Boolean).join(" · ")),
                el("p", { className: "small", id: "accuracy" }, "Accuracy: you ", el("strong", {}, percentText(game.accuracy[0])),
                    ", opponent ", el("strong", {}, percentText(game.accuracy[1])))),
            bars.root,
            el("div", { className: "row" }, ...backward, ...onward, step("⇅ Flip", "Turn the board (F)", flip), playHere)),
        el("div", { className: "stack" }, caption, graph.root, moments, moves, el("div", { className: "card" }, summary),
            el("p", { className: "row small" },
                index + 1 < data.games.length ? el("a", { href: `#games/${index + 1}` }, "Older game") : null,
                index > 0 ? el("a", { href: `#games/${index - 1}` }, "Newer game") : null,
                el("a", { href: "#games" }, "All games"))));

    function onKey(event) {
        if (event.target.closest?.("input, select") || event.altKey || event.ctrlKey || event.metaKey) return;
        const action = { ArrowLeft: back, ArrowRight: forward, Home: () => go(0), End: () => go(total),
            Escape: () => { if (line || quiz) backToGame(); }, f: flip }[event.key];
        if (!action) return;
        event.preventDefault();
        action();
    }
    document.addEventListener("keydown", onKey);
    go(startPly, false);
    return { root, mounted: render,
        close: () => document.removeEventListener("keydown", onKey) };
}

/** A crosshair and tooltip for a line graph with a point at every whole x up to `last`; returns the tooltip. */
function addHover(svg, { x, last, box: { W, H, LEFT, RIGHT, TOP, BOTTOM }, label, onPick }) {
    const hover = svgEl("line", { y1: TOP, y2: H - BOTTOM, class: "hover", visibility: "hidden" });
    const tip = el("div", { className: "tip", hidden: true });
    svg.append(hover);
    const nearest = (event) => {
        const box = svg.getBoundingClientRect();
        const at = (event.clientX - box.left) / box.width * W;
        return Math.max(0, Math.min(last, Math.round((at - LEFT) / (W - LEFT - RIGHT) * last)));
    };
    svg.addEventListener("pointermove", (event) => {
        const k = nearest(event), [value, name] = label(k);
        hover.setAttribute("x1", x(k));
        hover.setAttribute("x2", x(k));
        hover.setAttribute("visibility", "visible");
        tip.replaceChildren(el("strong", {}, value), ` ${name}`);
        tip.hidden = false;
        tip.style.left = `${100 * x(k) / W}%`;
        tip.style.transform = `translateX(${k > last / 2 ? "calc(-100% - 8px)" : "8px"})`;
    });
    svg.addEventListener("pointerleave", () => { tip.hidden = true; hover.setAttribute("visibility", "hidden"); });
    svg.addEventListener("click", (event) => onPick(nearest(event)));
    return tip;
}

/** Your accuracy in every game, oldest first, with the average of the latest games as a line. */
function accuracyGraph(games) {
    const W = innerWidth > 800 ? Math.min(1040, innerWidth - 540) : Math.max(300, innerWidth - 60);    // about its size on the page
    const H = 220, LEFT = 38, RIGHT = 10, TOP = 10, BOTTOM = 22;
    const box = { W, H, LEFT, RIGHT, TOP, BOTTOM };
    const values = games.map(({ game }) => game.accuracy[0]);
    const low = Math.min(60, Math.floor(Math.min(...values) / 20) * 20), last = values.length - 1;
    const x = (k) => LEFT + (W - LEFT - RIGHT) * k / last;
    const y = (v) => TOP + (H - TOP - BOTTOM) * (100 - v) / (100 - low);
    const average = values.map((_, k) => (k + 1 < RECENT_GAMES ? null : mean(values.slice(k + 1 - RECENT_GAMES, k + 1))));

    const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img",
        "aria-label": "Your accuracy game by game. The list of games below has the same numbers." });
    const label = (props, text) => { const node = svgEl("text", props); node.textContent = text; return node; };
    for (let v = low; v <= 100; v += 20) {
        svg.append(svgEl("line", { x1: LEFT, x2: W - RIGHT, y1: y(v), y2: y(v), class: "grid" }),
            label({ x: LEFT - 6, y: y(v) + 4, "text-anchor": "end" }, `${v}%`));
    }
    svg.append(label({ x: LEFT, y: H - 6 }, games[0].game.date || "oldest"),
        label({ x: W - RIGHT, y: H - 6, "text-anchor": "end" }, games[last].game.date || "newest"));
    values.forEach((v, k) => svg.append(svgEl("circle", { cx: x(k), cy: y(v), r: 3, class: "game" })));
    const line = average.flatMap((v, k) => (v === null ? [] : [`${x(k).toFixed(1)},${y(v).toFixed(1)}`]));
    if (line.length > 1) svg.append(svgEl("path", { d: `M${line.join("L")}`, class: "average" }));

    const tip = addHover(svg, { x, last, box,
        label: (k) => [percentText(values[k]), `${games[k].game.date || "undated"}, ${RESULTS[games[k].game.result].toLowerCase()} against ` +
            `${games[k].game.opponent}${average[k] === null ? "" : ` · average ${percentText(average[k])}`}`],
        onPick: (k) => { location.hash = `#games/${games[k].index}`; } });
    return el("figure", { className: "graph" },
        el("figcaption", {}, el("h3", {}, "Game by game"), el("span", { className: "small muted" }, el("i", { className: "dot game" }), "a game, click to open it",
            line.length > 1 ? el("i", { className: "dash" }) : null, line.length > 1 ? `average of ${RECENT_GAMES} games` : null)),
        el("div", { className: "plot" }, svg, tip));
}

/** Winning chances over the game: one line, blue wash when you are better, red when worse. */
function evalGraph({ values, marks, label, onPick }) {
    const W = 520, H = 150, LEFT = 54, RIGHT = 8, TOP = 8, BOTTOM = 8;
    const last = Math.max(1, values.length - 1);
    const x = (k) => LEFT + (W - LEFT - RIGHT) * k / last;
    const y = (v) => TOP + (H - TOP - BOTTOM) * (1 - v) / 2;
    const line = values.map((v, k) => `${k ? "L" : "M"}${x(k).toFixed(1)},${y(v).toFixed(1)}`).join("");
    const area = `${line}L${x(values.length - 1)},${y(0)}L${x(0)},${y(0)}Z`;

    const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img",
        "aria-label": "Your winning chances during the game. The list of moves below gives the same information as text." });
    const clip = (id, top, height) => svgEl("clipPath", { id }, svgEl("rect", { x: 0, y: top, width: W, height }));
    svg.append(svgEl("defs", {}, clip("better", 0, y(0)), clip("worse", y(0), H - y(0))));
    for (const [v, name] of [[1, "Winning"], [0, "Even"], [-1, "Losing"]]) {
        const text = svgEl("text", { x: LEFT - 6, y: y(v) + (v > 0 ? 9 : v < 0 ? 0 : 4), "text-anchor": "end" });
        text.textContent = name;
        svg.append(svgEl("line", { x1: LEFT, x2: W - RIGHT, y1: y(v), y2: y(v), class: "grid" }), text);
    }
    svg.append(svgEl("path", { d: area, class: "better", "clip-path": "url(#better)" }),
        svgEl("path", { d: area, class: "worse", "clip-path": "url(#worse)" }),
        svgEl("path", { d: line, class: "line" }));
    const cursor = svgEl("line", { y1: TOP, y2: H - BOTTOM, class: "cursor" });
    svg.append(cursor);
    for (const k of marks) svg.append(svgEl("circle", { cx: x(k), cy: y(values[k]), r: 4.5, class: "mark" }));

    const tip = addHover(svg, { x, last, box: { W, H, LEFT, RIGHT, TOP, BOTTOM }, label, onPick });
    const root = el("figure", { className: "graph card" },
        el("figcaption", {}, el("h3", {}, "Your winning chances"),
            marks.length ? el("span", { className: "small muted" }, el("i", { className: "dot" }), "your misses, mistakes and blunders") : null),
        el("div", { className: "plot" }, svg, tip));
    return { root, select(k) { cursor.setAttribute("x1", x(k)); cursor.setAttribute("x2", x(k)); } };
}
