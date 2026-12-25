"""Run a page in a real headless browser and return what its test script reports."""

from __future__ import annotations

import html
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

_CANDIDATES = (
    "google-chrome", "chromium", "chromium-browser", "chrome", "msedge",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
)

# `scenario` is the body of an async function; its return value is the result.
_RUNNER = """
<script>
(async () => {
    const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
    let result;
    try { result = { value: await (async () => { %s })() }; }
    catch (error) { result = { error: String(error.stack || error) }; }
    const out = document.createElement("pre");
    out.id = "test-result";
    out.textContent = JSON.stringify(result);
    document.body.append(out);
})();
</script>
"""


def find_browser() -> str | None:
    if os.environ.get("BROWSER_PATH"):
        return os.environ["BROWSER_PATH"]
    return next((path for c in _CANDIDATES if (path := shutil.which(c))), None)


def run_in_browser(page: str, scenario: str, tmp_path: Path):
    browser = find_browser()
    if browser is None:
        if os.environ.get("CI"):
            pytest.fail("no Chrome, Chromium or Edge on this CI machine")
        pytest.skip("no Chrome, Chromium or Edge found (set BROWSER_PATH)")
    file = tmp_path / "test-page.html"
    head, end = page.rsplit("</body>", 1)
    file.write_text(head + _RUNNER % scenario + "</body>" + end, encoding="utf-8")
    # A profile of its own: the tests never touch the user's browser data.
    args = [browser, "--headless=new", "--disable-gpu", "--no-first-run", "--disable-extensions",
            f"--user-data-dir={tmp_path / 'profile'}", "--window-size=1200,900", "--virtual-time-budget=10000"]
    if os.environ.get("CI"):
        args.append("--no-sandbox")
    done = subprocess.run([*args, "--dump-dom", file.as_uri()], capture_output=True, timeout=60, check=False)
    dom = done.stdout.decode("utf-8", "replace")
    match = re.search(r'<pre id="test-result">(.*?)</pre>', dom, re.S)
    assert match, f"the test script did not finish: {dom[-800:]} {done.stderr.decode('utf-8', 'replace')[-800:]}"
    result = json.loads(html.unescape(match[1]))
    assert "error" not in result, result["error"]
    return result["value"]
