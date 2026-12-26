"use strict";

// Small DOM helper: el("p", { className: "x", onclick }, "text", child)
function el(tag, props = {}, ...children) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(props)) {
        if (key.includes("-") || key === "role") node.setAttribute(key, value);
        else node[key] = value;
    }
    node.append(...children.filter((c) => c !== null && c !== undefined));
    return node;
}

function svgEl(tag, attrs = {}, ...children) {
    const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
    node.append(...children);
    return node;
}

const PIECE_NAMES = { p: "pawn", n: "knight", b: "bishop", r: "rook", q: "queen", k: "king" };

function pieceSvg(color, type) {
    return svgEl("svg", { viewBox: "0 0 45 45" },
        svgEl("use", { href: `#${color === "w" ? "white" : "black"}-${PIECE_NAMES[type]}` }));
}

function splitUci(uci) {
    return { from: uci.slice(0, 2), to: uci.slice(2, 4), ...(uci[4] ? { promotion: uci[4] } : {}) };
}

/**
 * A chess board. show(fen, options) draws a position; with `onMove`, the side
 * to move can be played by dragging, by clicking two squares or by keyboard.
 * With `onPick` instead, any square can be chosen and is only reported.
 * `arrows` holds { uci, color } for an arrow and { square, color } for a circle.
 * The right mouse button draws arrows and circles of your own; they stay until
 * the position changes or you click on the board.
 */
function createBoard() {
    const root = el("div", { className: "board", role: "group", "aria-label": "Chess board" });
    const squares = new Map();
    let chess = null, onMove = null, onPick = null, picked = null, dragging = null;
    let position = "", turned = false, drawn = [], drawnLayer = null, drawingFrom = null;

    function draw({ flipped = false, last = null, arrows = [] }) {
        turned = flipped;
        const files = [..."abcdefgh"], ranks = [..."87654321"];
        if (flipped) { files.reverse(); ranks.reverse(); }
        const inCheck = chess.in_check();
        const focused = document.activeElement?.dataset?.square;
        squares.clear();
        root.replaceChildren();
        root.classList.toggle("live", Boolean(onMove));
        root.classList.toggle("choose", Boolean(onPick));
        for (const rank of ranks) for (const file of files) {
            const name = file + rank, piece = chess.get(name);
            const sq = el("button", { type: "button", className: "sq", tabIndex: onMove || onPick ? 0 : -1 });
            sq.dataset.square = name;
            if ((files.indexOf(file) + ranks.indexOf(rank)) % 2) sq.classList.add("dark");
            if (last && (last.from === name || last.to === name)) sq.classList.add("last");
            if (piece) {
                sq.append(pieceSvg(piece.color, piece.type));
                if (piece.color === chess.turn()) {
                    sq.classList.add("own");
                    if (inCheck && piece.type === "k") sq.classList.add("check");
                }
            }
            sq.setAttribute("aria-label", piece
                ? `${name}, ${piece.color === "w" ? "white" : "black"} ${PIECE_NAMES[piece.type]}` : `${name}, empty`);
            if (rank === ranks[7]) sq.append(el("i", { className: "file" }, file));
            if (file === files[0]) sq.append(el("i", { className: "rank" }, rank));
            squares.set(name, sq);
            root.append(sq);
        }
        if (arrows.length) root.append(arrowLayer(arrows, flipped));
        drawnLayer = null;
        showDrawn();
        if (focused) squares.get(focused)?.focus();
    }

    function arrowLayer(arrows, flipped) {
        const layer = svgEl("svg", { viewBox: "0 0 8 8", class: "arrows" });
        const centre = (name) => {
            const x = name.charCodeAt(0) - 97, y = 8 - Number(name[1]);
            return flipped ? [7.5 - x, 7.5 - y] : [x + 0.5, y + 0.5];
        };
        for (const { uci, square, color } of arrows) {
            if (square) {
                const [cx, cy] = centre(square);
                layer.append(svgEl("circle", { cx, cy, r: 0.44, fill: "none", "stroke-width": 0.08, style: `stroke:var(${color})` }));
                continue;
            }
            const { from, to } = splitUci(uci);
            const [x1, y1] = centre(from), [x2, y2] = centre(to);
            const length = Math.hypot(x2 - x1, y2 - y1), ux = (x2 - x1) / length, uy = (y2 - y1) / length;
            const bx = x2 - ux * 0.4, by = y2 - uy * 0.4;        // where the head starts
            const style = `var(${color})`;
            const arrow = svgEl("g", { opacity: 0.85 },
                svgEl("line", { x1, y1, x2: bx, y2: by, "stroke-width": 0.16, style: `stroke:${style}` }),
                svgEl("polygon", {
                    points: `${x2},${y2} ${bx - uy * 0.22},${by + ux * 0.22} ${bx + uy * 0.22},${by - ux * 0.22}`,
                    style: `fill:${style}`,
                }));
            layer.append(arrow);
        }
        return layer;
    }

    function showDrawn() {
        drawnLayer?.remove();
        drawnLayer = drawn.length ? arrowLayer(drawn, turned) : null;
        if (drawnLayer) root.append(drawnLayer);
    }

    /** Adds your own arrow or circle, or takes it away again. */
    function toggleDrawn(from, to) {
        const mark = from === to ? { square: from } : { uci: from + to };
        const same = (m) => m.square === mark.square && m.uci === mark.uci;
        drawn = drawn.some(same) ? drawn.filter((m) => !same(m)) : [...drawn, { ...mark, color: "--draw" }];
        showDrawn();
    }

    const squareAt = (event) => document.elementFromPoint(event.clientX, event.clientY)?.closest?.(".sq")?.dataset.square;

    const targets = (from) => chess.moves({ square: from, verbose: true });

    function pick(name) {
        picked = name;
        for (const [square, sq] of squares) sq.classList.remove("pick", "target", "own-not");
        if (!name) return;
        squares.get(name).classList.add("pick");
        for (const move of targets(name)) {
            squares.get(move.to).classList.add("target");
            if (chess.get(move.to)) squares.get(move.to).classList.add("own-not");
        }
    }

    function play(from, to) {
        const options = targets(from).filter((m) => m.to === to);
        if (!options.length) return false;
        pick(null);
        if (options.some((m) => m.promotion)) askPromotion(from, to);
        else onMove(from + to);
        return true;
    }

    function askPromotion(from, to) {
        const box = el("div", { className: "promote", role: "dialog", "aria-label": "Promote to" });
        for (const type of "qrbn") {
            const button = el("button", { type: "button", "aria-label": PIECE_NAMES[type] }, pieceSvg(chess.turn(), type));
            button.addEventListener("click", (event) => { event.stopPropagation(); box.remove(); onMove(from + to + type); });
            box.append(button);
        }
        box.addEventListener("click", () => box.remove());
        root.append(box);
        box.firstChild.focus();
    }

    function press(name) {
        if (picked && picked !== name && play(picked, name)) return;
        pick(picked !== name && squares.get(name).classList.contains("own") ? name : null);
    }

    root.addEventListener("pointerdown", (event) => {
        const name = event.target.closest?.(".sq")?.dataset.square;
        drawingFrom = event.button === 2 ? name : null;
        if (!event.button && drawn.length) { drawn = []; showDrawn(); }
        if (onPick && name && !event.button) return onPick(name);
        if (!onMove || !name || event.button) return;
        event.preventDefault();
        const wasPicked = picked === name;
        if (wasPicked) dragging = { name, wasPicked, x: event.clientX, y: event.clientY };
        else {
            press(name);
            if (picked === name) dragging = { name, wasPicked, x: event.clientX, y: event.clientY };
        }
    });
    window.addEventListener("pointermove", (event) => {
        if (!dragging) return;
        const piece = squares.get(dragging.name)?.querySelector("svg");
        if (piece) {
            piece.style.transform = `translate(${event.clientX - dragging.x}px, ${event.clientY - dragging.y}px)`;
            piece.parentNode.style.zIndex = 2;
        }
    });
    const endDrag = (event) => {
        const from = drawingFrom;
        drawingFrom = null;
        if (from && event.type === "pointerup" && root.isConnected) {
            const to = squareAt(event);
            if (to) toggleDrawn(from, to);
        }
        if (!dragging) return;
        const { name, wasPicked } = dragging;
        dragging = null;
        const sq = squares.get(name), piece = sq?.querySelector("svg");
        if (piece) { piece.style.transform = ""; sq.style.zIndex = ""; }
        if (event.type === "pointercancel" || !onMove) return;
        const over = squareAt(event);
        if (over && over !== name) play(name, over);
        else if (over === name && wasPicked) pick(null);
    };
    window.addEventListener("pointerup", endDrag);
    window.addEventListener("pointercancel", endDrag);
    root.addEventListener("contextmenu", (event) => event.preventDefault());
    // Pointer presses are handled above; a click without one comes from the keyboard.
    root.addEventListener("click", (event) => {
        const name = event.target.closest?.(".sq")?.dataset.square;
        if (!name || event.detail !== 0) return;
        if (onPick) onPick(name);
        else if (onMove) press(name);
    });

    return {
        root,
        show(fen, options = {}) {
            if (fen !== position) drawn = [];
            position = fen;
            chess = new Chess(fen);
            onMove = options.onMove ?? null;
            onPick = options.onPick ?? null;
            picked = dragging = null;
            draw(options);
        },
    };
}
