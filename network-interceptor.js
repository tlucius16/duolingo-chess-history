// --------------------------------------------------
// Duolingo Chess - Network Interceptor
//
// Este script roda no "world: MAIN" (contexto real da página),
// ou seja, no mesmo mundo em que o próprio React do Duolingo faz
// suas requisições. Isso permite capturar a resposta EXATA que o
// site usa pra renderizar a lista de partidas, no exato momento
// em que ela é buscada - eliminando qualquer corrida entre "nosso"
// fetch e o DOM sendo atualizado pelo site.
//
// Os dados capturados são repassados ao content script (mundo
// isolado) via CustomEvent, já que os dois mundos não compartilham
// variáveis diretamente.
// --------------------------------------------------

(() => {
    const MATCHES_LIST_URL_RE = /\/chess\/1\/\d+\/matches(?:\?|$)/;
    const EVENT_NAME = "duolingo-chess:matches";

    function broadcast(url, data) {
        window.dispatchEvent(
            new CustomEvent(EVENT_NAME, {
                detail: { url, data }
            })
        );
    }

    // ---------------- which match is in which row ----------------
    //
    // The page does not write match ids into its HTML, but React keeps the
    // data of every row on its DOM node, where only this world can see it. The
    // content script sends the ids it knows (as JSON, the detail must be a
    // string to cross worlds) and reads the answer from data-duo-chess-id.

    const ROW_SELECTOR = '[data-test="chess-match-history-row"]';
    const IDENTIFY_EVENT = "duolingo-chess:identify-rows";
    const MAX_DEPTH = 15;

    function idFromProps(props, known) {
        if (!props || typeof props !== "object") return null;

        const candidates = [
            props.matchId,
            ...Object.values(props).map((value) =>
                value && typeof value === "object" ? value.matchId : null
            )
        ];

        return candidates.map(String).find((id) => known.has(id)) ?? null;
    }

    function matchIdOfRow(row, known) {
        const key = Object.keys(row).find((name) =>
            name.startsWith("__reactFiber$")
        );

        let fiber = key ? row[key] : null;

        for (let depth = 0; fiber && depth < MAX_DEPTH; depth++) {
            const element = fiber.stateNode;

            // From an element with several rows upwards, the data describes
            // the whole list and no longer this row.
            if (
                element instanceof Element &&
                element !== row &&
                element.querySelectorAll(ROW_SELECTOR).length > 1
            ) {
                return null;
            }

            const id =
                idFromProps(fiber.memoizedProps, known) ??
                (known.has(String(fiber.key)) ? String(fiber.key) : null);

            if (id) return id;

            fiber = fiber.return;
        }

        return null;
    }

    window.addEventListener(IDENTIFY_EVENT, (event) => {
        const rows = [...document.querySelectorAll(ROW_SELECTOR)];
        let ids = [];

        try {
            const known = new Set(JSON.parse(event.detail));
            ids = rows.map((row) => matchIdOfRow(row, known));
        } catch (_) {
            // React's internals changed: leave the rows unidentified.
        }

        rows.forEach((row, index) => {
            const id = ids[index];

            // The same id on two rows means it did not come from the row itself.
            if (id && ids.indexOf(id) === ids.lastIndexOf(id)) {
                row.dataset.duoChessId = id;
            } else {
                delete row.dataset.duoChessId;
            }
        });
    });

    // ---------------- fetch ----------------

    const originalFetch = window.fetch;

    window.fetch = async function (...args) {
        const response = await originalFetch.apply(this, args);

        try {
            const input = args[0];
            const url =
                typeof input === "string"
                    ? input
                    : input?.url ?? "";

            if (MATCHES_LIST_URL_RE.test(url)) {
                response
                    .clone()
                    .json()
                    .then((data) => broadcast(url, data))
                    .catch(() => {
                        // Resposta não era JSON ou já foi consumida; ignora.
                    });
            }
        } catch (_) {
            // Nunca deixa a interceptação quebrar a requisição real.
        }

        return response;
    };

    // ---------------- XMLHttpRequest ----------------

    const originalOpen = XMLHttpRequest.prototype.open;
    const originalSend = XMLHttpRequest.prototype.send;

    XMLHttpRequest.prototype.open = function (method, url, ...rest) {
        this.__duoChessUrl = url;
        return originalOpen.call(this, method, url, ...rest);
    };

    XMLHttpRequest.prototype.send = function (...args) {
        this.addEventListener("load", () => {
            try {
                if (
                    this.__duoChessUrl &&
                    MATCHES_LIST_URL_RE.test(this.__duoChessUrl)
                ) {
                    const data = JSON.parse(this.responseText);
                    broadcast(this.__duoChessUrl, data);
                }
            } catch (_) {
                // Resposta não era JSON esperado; ignora.
            }
        });

        return originalSend.apply(this, args);
    };
})();
