const api = globalThis.browser ?? globalThis.chrome;

console.log("[Duolingo Chess] Content script loaded.");

const ROW_SELECTOR = '[data-test="chess-match-history-row"]';
const IDENTIFY_EVENT = "duolingo-chess:identify-rows";

let lastRowCount = 0;
let lastRowSummary = "";
let historyMatches = [];
let fallbackFetchTimer = null;
let fallbackRowCount = null; // the number of rows the last fallback was for

// --------------------------------------------------
// Fonte primária de dados: interceptação de rede
//
// O network-interceptor.js (rodando no world MAIN) nos avisa toda
// vez que a PRÓPRIA página busca a lista de partidas - inclusive
// depois de uma partida nova terminar, já que o Duolingo precisa
// buscar os dados atualizados pra renderizar a nova row. Usamos
// exatamente essa resposta, sem fazer uma requisição paralela nossa
// e sem depender de "adivinhar" pela contagem de rows no DOM.
// --------------------------------------------------

window.addEventListener("duolingo-chess:matches", (event) => {
    const matches = event.detail?.data?.matchHistory ?? [];

    console.log(
        "[Duolingo Chess] Histórico interceptado da própria página:",
        matches.length,
        "partidas"
    );

    applyFreshHistory(matches);
});

function applyFreshHistory(matches) {
    historyMatches = mergeHistory(historyMatches, matches);

    clearFallbackTimer();
    attachMatchesToRows();
}

// --------------------------------------------------
// Mescla o histórico já conhecido com uma resposta nova.
//
// O endpoint de partidas é usado tanto pra buscar a lista
// completa (carregamento inicial, ou refetch depois de uma
// partida nova terminar) quanto pra buscar só a PRÓXIMA PÁGINA
// quando o usuário rola a lista pra baixo. Nesse segundo caso,
// a resposta interceptada tem só um lote, bem menor que o total
// de linhas já renderizadas no DOM.
//
// Se tratássemos toda resposta como "a lista inteira e definitiva"
// (substituindo historyMatches direto), uma resposta de paginação
// faria a gente achar que sobraram linhas "extras" no DOM e
// removê-las - é exatamente isso que causava a lista bugando ao
// rolar. Por isso: só substituímos quando a resposta nova já cobre
// tudo que tínhamos (ou seja, é de fato a fonte completa); caso
// contrário, só acrescentamos ao final os itens que ainda não
// conhecíamos.
// --------------------------------------------------

function mergeHistory(existing, incoming) {
    if (existing.length === 0) {
        return incoming;
    }

    const incomingIds = new Set(
        incoming.map((match) => match.matchId)
    );

    const coversExisting = existing.every(
        (match) => incomingIds.has(match.matchId)
    );

    if (coversExisting) {
        return incoming;
    }

    const existingIds = new Set(
        existing.map((match) => match.matchId)
    );

    // The list is newest first: unknown matches before the first known one
    // are new games, the others are older ones from the next page.
    const isNew = (match) => !existingIds.has(match.matchId);
    const firstKnown = incoming.findIndex((match) => !isNew(match));
    const newest = firstKnown > 0 ? incoming.slice(0, firstKnown) : [];
    const older = incoming.slice(newest.length).filter(isNew);

    return [...newest, ...existing, ...older];
}

function clearFallbackTimer() {
    if (fallbackFetchTimer) {
        clearTimeout(fallbackFetchTimer);
        fallbackFetchTimer = null;
    }
}

// --------------------------------------------------
// Rede de segurança: busca via background
//
// Só é usada se a interceptação de rede não trouxer dados a tempo
// (ex.: primeiro carregamento da página, extensão instalada depois
// da página já ter carregado, ou o Duolingo mudando a forma como
// busca os dados). Nunca reaplica dados velhos por cima de rows
// já deslocadas - só entra em ação quando os dados que temos estão
// desatualizados em relação ao DOM.
// --------------------------------------------------

async function fetchHistoryFallback() {
    try {
        console.log(
            "[Duolingo Chess] Fallback: buscando histórico via background..."
        );

        const history = await api.runtime.sendMessage({
            type: "GET_MATCH_HISTORY"
        });

        applyFreshHistory(history.matchHistory ?? []);

    } catch (error) {
        console.error(
            "[Duolingo Chess] Erro no fallback de histórico:",
            error
        );

        // Permite tentar de novo numa próxima mutação do DOM.
        fallbackRowCount = null;
    }
}

function scheduleFallbackIfStale(rowCount) {
    // Once per number of rows, so that a row that never gets a match (such as
    // a game in progress) does not make us request the history over and over.
    if (fallbackFetchTimer || fallbackRowCount === rowCount) return;

    fallbackFetchTimer = setTimeout(() => {
        fallbackFetchTimer = null;
        fallbackRowCount = rowCount;
        fetchHistoryFallback();
    }, 1500);
}

// --------------------------------------------------
// Which match does each row show?
//
// The row's own match id, read from React by network-interceptor.js. Only if
// that finds nothing at all do we go by position, and then only when no row
// contradicts it: no button is better than a button for the wrong game.
// --------------------------------------------------

function matchesOfRows(rows) {
    window.dispatchEvent(
        new CustomEvent(IDENTIFY_EVENT, {
            detail: JSON.stringify(
                historyMatches.map((match) => String(match.matchId))
            )
        })
    );

    const byId = new Map(
        historyMatches.map((match) => [String(match.matchId), match])
    );
    const identified = rows.map(
        (row) => byId.get(row.dataset.duoChessId) ?? null
    );

    if (identified.some(Boolean)) return identified;

    const positionsFit =
        rows.length === historyMatches.length &&
        rows.every((row, index) => rowCanShow(row, historyMatches[index]));

    return rows.map((_, index) =>
        positionsFit ? historyMatches[index] : null
    );
}

function rowCanShow(row, match) {
    const text = row.textContent;
    const digits = text.replace(/(\d)[.,\s](?=\d{3})/g, "$1"); // 1.041 -> 1041

    return (
        (!match.opponentName || text.includes(match.opponentName)) &&
        (!match.opponentEloRating ||
            digits.includes(String(match.opponentEloRating)))
    );
}

/** Adds the buttons and returns how many rows have no known match. */
function attachMatchesToRows() {
    const rows = [...document.querySelectorAll(ROW_SELECTOR)];
    const matches = matchesOfRows(rows);

    rows.forEach((row, index) => {
        if (matches[index]) {
            addExportButton(row);
        } else {
            removeExportButtons(row);
        }
    });

    const known = matches.filter(Boolean).length;
    const how = rows.some((row) => row.dataset.duoChessId) ? "id" : "position";
    const summary = `${known} of ${rows.length} rows matched by ${how}`;

    if (summary !== lastRowSummary) {
        console.log("[Duolingo Chess]", summary);
        lastRowSummary = summary;
    }

    return rows.length - known;
}

/** The match a row shows right now: the page may have reused the row. */
function currentMatchOf(row) {
    const rows = [...document.querySelectorAll(ROW_SELECTOR)];
    const match = matchesOfRows(rows)[rows.indexOf(row)];

    if (!match) {
        throw new Error("Cannot tell which match this row shows.");
    }

    return match;
}

function removeExportButtons(row) {
    row.querySelectorAll("[data-duo-chess-button]").forEach((button) =>
        button.remove()
    );

    delete row.dataset.pgnButtonAdded;
}

function addExportButton(row) {
    if (row.dataset.pgnButtonAdded === "true") return;

    const exportButton = document.createElement("button");
    exportButton.textContent = "Export PGN";
    exportButton.type = "button";
    exportButton.dataset.duoChessButton = "export";

    exportButton.addEventListener("click", async (event) => {
        event.preventDefault();
        event.stopPropagation();
        await handleExportClick(row, exportButton);
    });

    const copyButton = document.createElement("button");
    copyButton.textContent = "Copy PGN";
    copyButton.type = "button";
    copyButton.dataset.duoChessButton = "copy";

    copyButton.addEventListener("click", async (event) => {
        event.preventDefault();
        event.stopPropagation();
        await handleCopyClick(row, copyButton);
    });

    row.appendChild(exportButton);
    row.appendChild(copyButton);

    row.dataset.pgnButtonAdded = "true";
}

async function handleExportClick(row, button) {
    await runWithButton(button, "Downloaded!", async () => {
        const match = currentMatchOf(row);

        downloadPGN(
            await generatePGN(match),
            createPGNFilename(opponentNameOf(match), match.matchId)
        );
    });
}

async function handleCopyClick(row, button) {
    await runWithButton(button, "Copied!", async () => {
        const pgn = await generatePGN(currentMatchOf(row));

        await navigator.clipboard.writeText(pgn);
    });
}

async function runWithButton(button, doneText, action) {
    const label = button.textContent;

    button.disabled = true;
    button.textContent = "Loading...";

    try {
        await action();

        button.textContent = doneText;

    } catch (error) {
        console.error("[Duolingo Chess] Error creating the PGN:", error);

        button.textContent = "Error";

    } finally {
        setTimeout(() => {
            button.disabled = false;
            button.textContent = label;
        }, 1500);
    }
}

function opponentNameOf(match) {
    return match.opponentName || "Duolingo Bot";
}

async function generatePGN(historyMatch) {
    const matchId = historyMatch.matchId;

    const response = await api.runtime.sendMessage({
        type: "GET_MATCH",
        matchId
    });

    const match = response.match;

    if (!match) {
        throw new Error("Match data not found.");
    }

    if (!Array.isArray(match.moveHistory)) {
        throw new Error("moveHistory not found.");
    }

    const chess = new Chess();
    const sanMoves = [];

    for (const uciMove of match.moveHistory) {
        const from = uciMove.substring(0, 2);
        const to = uciMove.substring(2, 4);
        const promotion = uciMove.substring(4, 5);

        const move = chess.move({
            from,
            to,
            ...(promotion ? { promotion } : {})
        });

        if (!move) {
            throw new Error(`Invalid move: ${uciMove}`);
        }

        sanMoves.push(move.san);
    }

    const result = getPGNResult(match.outcome);

    const opponentName = opponentNameOf(historyMatch);

    let whiteName;
    let blackName;

    if (match.playerColor === "white") {
        whiteName = "You";
        blackName = opponentName;
    } else {
        whiteName = opponentName;
        blackName = "You";
    }

    const moveText = buildMoveText(sanMoves, result);

    return buildPGN({
        match,
        whiteName,
        blackName,
        result,
        moveText
    });
}

function getPGNResult(outcome) {
    switch (outcome) {
        case "white":
            return "1-0";

        case "black":
            return "0-1";

        case "draw":
            return "1/2-1/2";

        default:
            return "*";
    }
}


// Duolingo sends no start time, but it does send when each move was made. The
// first entries are 0 in a few matches; 0 means "unknown".
function getStartDate(match) {
    const timestamp = (match.moveTimestamps ?? [])
        .slice(0, 4)
        .find((value) => Number(value) > 0);

    return timestamp ? new Date(Number(timestamp)) : null;
}


function buildMoveText(sanMoves, result) {
    const moves = [];

    for (let i = 0; i < sanMoves.length; i += 2) {
        const moveNumber = Math.floor(i / 2) + 1;

        let move = `${moveNumber}. ${sanMoves[i]}`;

        if (sanMoves[i + 1]) {
            move += ` ${sanMoves[i + 1]}`;
        }

        moves.push(move);
    }

    return `${moves.join(" ")} ${result}`;
}


function buildPGN({
    match,
    whiteName,
    blackName,
    result,
    moveText
}) {
    const start = getStartDate(match);
    const [date, time] = start
        ? start.toISOString().split(/[T.]/)
        : [null, null];
    const pgnDate = date ? date.replaceAll("-", ".") : "????.??.??";

    const headers = [
        `[Event "Duolingo Chess"]`,
        `[Site "Duolingo"]`,
        `[Date "${pgnDate}"]`,
        `[Round "-"]`,
        `[White "${escapePGNValue(whiteName)}"]`,
        `[Black "${escapePGNValue(blackName)}"]`,
        `[Result "${result}"]`
    ];

    if (date) {
        headers.push(`[UTCDate "${pgnDate}"]`, `[UTCTime "${time}"]`);
    }

    return `${headers.join("\n")}\n\n${moveText}\n`;
}


function escapePGNValue(value) {
    return String(value)
        .replace(/\\/g, "\\\\")
        .replace(/"/g, '\\"')
        .replace(/\r?\n/g, " ");
}


function downloadPGN(pgn, filename) {
    const blob = new Blob(
        [pgn],
        {
            type: "application/x-chess-pgn;charset=utf-8"
        }
    );

    const url = URL.createObjectURL(blob);

    const link = document.createElement("a");

    link.href = url;
    link.download = filename;

    document.body.appendChild(link);

    link.click();

    link.remove();

    setTimeout(() => {
        URL.revokeObjectURL(url);
    }, 1000);
}



function createPGNFilename(opponentName, matchId) {
    const safeName = String(opponentName || "opponent")
        .replace(/[<>:"/\\|?*\x00-\x1F]/g, "")
        .replace(/\s+/g, "_")
        .substring(0, 50);

    const safeMatchId = String(matchId)
        .replace(/[<>:"/\\|?*\x00-\x1F]/g, "_");

    return `duolingo-chess-${safeName}-${safeMatchId}.pgn`;
}

function inspectMatches() {
    const rowCount = document.querySelectorAll(ROW_SELECTOR).length;

    if (rowCount === 0) return;

    if (rowCount !== lastRowCount) {
        console.log(
            "[Duolingo Chess] Match history changed:",
            lastRowCount,
            "→",
            rowCount
        );

        lastRowCount = rowCount;
    }

    // Sem histórico ainda, ou com rows que não conhecemos (ex.: uma partida
    // nova): espera a interceptação de rede e, se demorar, usa o fallback.
    if (historyMatches.length === 0 || attachMatchesToRows() > 0) {
        scheduleFallbackIfStale(rowCount);
    }
}

let inspectDebounceTimer = null;

function scheduleInspectMatches() {
    if (inspectDebounceTimer) {
        clearTimeout(inspectDebounceTimer);
    }

    inspectDebounceTimer = setTimeout(() => {
        inspectDebounceTimer = null;
        inspectMatches();
    }, 100);
}

const observer = new MutationObserver(() => {
    scheduleInspectMatches();
});

// Alguns navegadores podem carregar o content script depois que a
// interceptação já perdeu a primeira requisição de histórico (ex.:
// extensão instalada com a página já aberta). Se isso acontecer, o
// próprio inspectMatches() vai acionar o fallback via background
// assim que perceber que ainda não tem dados.

observer.observe(document.body, {
    childList: true,
    subtree: true
});

inspectMatches();