"use strict";

(() => {
    const data = JSON.parse(document.getElementById("data").textContent);
    const views = { train: ["Train", trainView] };

    function route() {
        const [name, ...args] = location.hash.slice(1).split("/");
        const key = Object.hasOwn(views, name) ? name : "train";
        document.getElementById("tabs").replaceChildren(...Object.entries(views).map(([id, [title]]) =>
            el("a", { href: `#${id}`, ...(id === key ? { "aria-current": "page" } : {}) }, title)));
        document.getElementById("view").replaceChildren(views[key][1](data, ...args).root);
    }

    window.addEventListener("hashchange", route);
    route();
})();
