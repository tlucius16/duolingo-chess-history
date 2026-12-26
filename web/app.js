"use strict";

(() => {
    const data = JSON.parse(document.getElementById("data").textContent);
    const views = { train: ["Train", trainView], games: ["Games", reviewView], play: ["Play", playView] };
    let current = null;

    function route() {
        const [name, ...args] = location.hash.slice(1).split("/");
        const key = Object.hasOwn(views, name) ? name : "train";
        document.getElementById("tabs").replaceChildren(...Object.entries(views).map(([id, [title]]) =>
            el("a", { href: `#${id}`, ...(id === key ? { "aria-current": "page" } : {}) }, title)));
        current?.close?.();
        current = views[key][1](data, ...args);
        document.getElementById("view").replaceChildren(current.root);
        current.mounted?.();
        scrollTo(0, 0);
    }

    window.addEventListener("hashchange", route);
    route();
})();
