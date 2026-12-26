"use strict";

// Game review: replay a game with Stockfish's evaluation. Evaluations are shown
// from your side everywhere: + is good for you.
const RESULTS = { win: "Won", draw: "Drawn", loss: "Lost" };
const KEY_MOMENTS = 6;

function winningChances(cp) {
    return 2 / (1 + Math.exp(-0.00368208 * Math.max(-1000, Math.min(1000, cp)))) - 1;
}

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
    const body = el("tbody");

    function update() {
        const words = search.value.toLowerCase().split(/\s+/).filter(Boolean);
        const shown = data.games.map((game, index) => ({ game, index })).filter(({ game }) =>
            (!result.value || game.result === result.value) &&
            words.every((w) => `${game.opponent} ${game.opening}`.toLowerCase().includes(w)));
        count.textContent = `${shown.length} game${shown.length === 1 ? "" : "s"}`;
        const sum = data.labels.map((_, i) => shown.reduce((n, { index }) => n + counts[index][i], 0));
        totals.replaceChildren(el("th", { colSpan: 4, scope: "row" }, "Your moves in these games"), el("th", { className: "wide" }), el("th"),
            ...countCells(sum));
        body.replaceChildren(...shown.map(({ game, index }) => el("tr", {},
            el("td", {}, el("a", { href: `#games/${index}` }, game.date || "undated")),
            el("td", {}, RESULTS[game.result]),
            el("td", {}, game.color === "w" ? "White" : "Black"),
            el("td", {}, game.opponent),
            el("td", { className: "wide" }, game.opening),
            el("td", { className: "num" }, game.acpl === null ? "–" : String(game.acpl)),
            ...countCells(counts[index]))));
    }
    result.addEventListener("change", update);
    search.addEventListener("input", update);
    update();
    return { root: el("div", { className: "stack game-list" },
        el("div", { className: "row" }, result, search, count),
        el("div", { className: "card scroll" }, el("table", {},
            el("thead", {}, el("tr", {}, ...["Date", "Result", "You", "Opponent"].map((t) => el("th", {}, t)),
                el("th", { className: "wide" }, "Opening"),
                el("th", { className: "num", title: "Average centipawn loss per move: lower is better" }, "Avg. loss"),
                ...data.labels.map((label) => el("th", { className: "num label", title: label.about },
                    labelSymbol(label), label.title))), totals),
            body))) };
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

    const evalText = (k) => {
        const mate = game.mate[k];
        if (mate !== undefined) return mate * sign > 0 ? `you mate in ${Math.abs(mate)}` : `you get mated in ${Math.abs(mate)}`;
        if (k === total && game.over === "checkmate") return "checkmate";
        if (k === total && game.over === "stalemate") return "stalemate";
        const pawns = game.evals[k] * sign / 100;
        return `${pawns > 0 ? "+" : pawns < 0 ? "−" : ""}${Math.abs(pawns).toFixed(1)}`;
    };
    const moveText = (ply) => `${Math.ceil(ply / 2)}${ply % 2 ? "." : "…"} ${game.san[ply - 1]}`;
    const sanAt = (k, uci) => new Chess(positions[k]).move(splitUci(uci)).san;
    const loss = (ply) => sign * (winningChances(game.evals[ply - 1]) - winningChances(game.evals[ply]));

    const board = createBoard();
    const caption = el("div", { "aria-live": "polite" });
    const moveButtons = [];
    let ply = -1;

    const graph = evalGraph({
        values: game.evals.map((cp) => winningChances(cp * sign)),
        marks: game.labels.flatMap((_, i) => (isCostly(i + 1) && mine(i + 1) ? [i + 1] : [])),
        label: (k) => [evalText(k), k ? moveText(k) : "Start"],
        onPick: (k) => go(k),
    });

    function go(k, replace = true) {
        k = Math.max(0, Math.min(total, k));
        if (k === ply) return;
        ply = k;
        const best = k > 0 ? game.best[k - 1] : null;
        const flawed = k > 0 && ["weak", "costly"].includes(labelOf(k).group);
        const reply = flawed ? game.best[k] : null;       // the answer that Stockfish's rating of the move rests on
        const arrows = [];
        if (flawed && best && best !== game.uci[k - 1]) arrows.push({ uci: best, color: "--accent" });
        if (reply) arrows.push({ uci: reply, color: "--bad" });
        board.show(positions[k], { flipped: game.color === "b", last: k ? splitUci(game.uci[k - 1]) : null, arrows });
        graph.select(k);
        moveButtons.forEach((b, i) => b.toggleAttribute("aria-current", i + 1 === k));
        const current = moveButtons[k - 1];
        if (current) moves.scrollTop = current.offsetTop - moves.clientHeight / 2;
        else moves.scrollTop = 0;

        caption.replaceChildren(el("p", {},
            el("strong", {}, k ? moveText(k) : "Start of the game"), ` · ${evalText(k)}`,
            k ? el("br") : null,
            k ? describe(k, flawed, best, reply) : null));
        if (replace) history.replaceState(null, "", `#games/${index}/${k}`);
    }

    function describe(k, flawed, best, reply) {
        const label = labelOf(k), who = mine(k) ? "Your" : "Their";
        const text = [labelSymbol(label), ` ${who} move: `, el("strong", {}, label.title)];
        if (!flawed) return el("span", {}, ...text, `. ${label.about}.`);
        const better = best && best !== game.uci[k - 1] ? ` Stockfish preferred ${sanAt(k - 1, best)} (blue arrow).` : "";
        const missed = reply && reply !== game.uci[k] && isCostly(k + 1);
        return el("span", {}, ...text, `, from ${evalText(k - 1)} to ${evalText(k)}.${better}`,
            ...(reply ? [" The best reply is ", el("strong", {}, sanAt(k, reply)), " (red arrow)",
                missed ? `, but ${mine(k) ? "your opponent" : "you"} missed it.` : "."] : []));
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
                moveText(p), labelSymbol(labelOf(p)))))
            : el("p", { className: "muted" }, "No misses, mistakes or blunders in this game."));

    const [yours, others] = [true, false].map((ofPlayer) => countLabels(data, game, ofPlayer));
    const summary = el("table", { className: "summary" },
        el("thead", {}, el("tr", {}, el("th", {}, "Moves"), el("th", { className: "num" }, "You"),
            el("th", { className: "num" }, "Opponent"))),
        el("tbody", {}, ...data.labels.map((label, i) => el("tr", { title: label.about },
            el("td", {}, labelSymbol(label), label.title), ...countCells([yours[i], others[i]])))));

    const step = (label, title, target) => el("button",
        { type: "button", className: "btn", title, "aria-label": title, onclick: () => go(target()) }, label);
    const root = el("div", { className: "review" },
        el("div", { className: "stack" },
            el("div", {}, el("h2", {}, gameTitle(game)),
                el("p", { className: "muted small" },
                    [game.date, game.opening, game.end].filter(Boolean).join(" · "))),
            board.root,
            el("div", { className: "row" },
                step("⏮", "First position", () => 0), step("◀", "Previous move", () => ply - 1),
                step("▶", "Next move", () => ply + 1), step("⏭", "Last position", () => total))),
        el("div", { className: "stack" }, caption, graph.root, moments, moves, el("div", { className: "card" }, summary),
            el("p", { className: "row small" },
                index + 1 < data.games.length ? el("a", { href: `#games/${index + 1}` }, "Older game") : null,
                index > 0 ? el("a", { href: `#games/${index - 1}` }, "Newer game") : null,
                el("a", { href: "#games" }, "All games"))));

    function onKey(event) {
        if (event.target.closest?.("input, select") || event.altKey || event.ctrlKey || event.metaKey) return;
        const target = { ArrowLeft: ply - 1, ArrowRight: ply + 1, Home: 0, End: total }[event.key];
        if (target === undefined) return;
        event.preventDefault();
        go(target);
    }
    document.addEventListener("keydown", onKey);
    go(startPly, false);
    return { root, mounted: () => { const k = ply; ply = -1; go(k, false); },
        close: () => document.removeEventListener("keydown", onKey) };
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
    const hover = svgEl("line", { y1: TOP, y2: H - BOTTOM, class: "hover", visibility: "hidden" });
    svg.append(hover, cursor);
    for (const k of marks) svg.append(svgEl("circle", { cx: x(k), cy: y(values[k]), r: 4.5, class: "mark" }));

    const tip = el("div", { className: "tip", hidden: true });
    const root = el("figure", { className: "graph card" },
        el("figcaption", {}, el("h3", {}, "Your winning chances"),
            marks.length ? el("span", { className: "small muted" }, el("i", { className: "dot" }), "your misses, mistakes and blunders") : null),
        el("div", { className: "plot" }, svg, tip));

    const nearest = (event) => {
        const box = svg.getBoundingClientRect();
        const at = (event.clientX - box.left) / box.width * W;
        return Math.max(0, Math.min(values.length - 1, Math.round((at - LEFT) / (W - LEFT - RIGHT) * last)));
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
    return { root, select(k) { cursor.setAttribute("x1", x(k)); cursor.setAttribute("x2", x(k)); } };
}
