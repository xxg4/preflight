"""web/static/: the page is served with the headers that keep it safe, and it is written so that what a scanned repo
contains can only ever reach the screen as text.

There is no browser here: these read the page's own files and the responses that carry them. The page was driven in
the in-app browser by hand (STATUS.md).
"""

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from web import jobs as checks
from web.server import CONTENT_SECURITY_POLICY, STATIC, create_app

PAGE = {name: (STATIC / name).read_text(encoding="utf-8") for name in ("index.html", "app.js", "theme.js", "app.css")}


@pytest.fixture
def client():
    made = create_app(checks.Jobs(background=lambda work: work()))
    yield TestClient(made, base_url="http://127.0.0.1:8000")
    made.state.jobs.close()


@pytest.mark.parametrize("path, media", [("/", "text/html"), ("/app.js", "javascript"), ("/theme.js", "javascript"),
                                         ("/app.css", "text/css"), ("/logo.svg", "image/svg+xml"),
                                         ("/logo-dark.svg", "image/svg+xml")])
def test_the_page_and_its_files_are_served(client, path, media):
    served = client.get(path)
    assert served.status_code == 200 and media in served.headers["content-type"]


def test_the_page_is_the_design_ported(client):
    page = client.get("/").text
    for screen in ("landing", "input", "processing", "questions", "error", "results"):
        assert f'id="screen-{screen}"' in page
    assert '<link rel="icon" href="/logo.svg" type="image/svg+xml">' in page
    assert "Know where you stand with PDPL" in page and "Where's your code?" in page


@pytest.mark.parametrize("path", ["/", "/app.js", "/api/health", "/api/jobs/nope"])
def test_every_response_carries_the_headers_that_keep_the_page_safe(client, path):
    headers = client.get(path).headers
    assert headers["content-security-policy"] == CONTENT_SECURITY_POLICY
    assert (headers["x-content-type-options"], headers["referrer-policy"], headers["x-frame-options"]) == \
        ("nosniff", "no-referrer", "DENY")
    assert headers["cache-control"] == ("no-store" if path.startswith("/api/") else "no-cache")


def test_the_policy_lets_the_page_run_only_its_own_code_and_reach_nothing_beyond_this_machine():
    assert "script-src 'self';" in CONTENT_SECURITY_POLICY and "unsafe" not in CONTENT_SECURITY_POLICY
    assert "frame-ancestors 'none'" in CONTENT_SECURITY_POLICY and "connect-src 'self'" in CONTENT_SECURITY_POLICY
    assert "font-src 'self'" in CONTENT_SECURITY_POLICY and "http" not in CONTENT_SECURITY_POLICY


@pytest.mark.parametrize("name", ["app.js", "theme.js"])
def test_the_page_inserts_text_only(name):
    """A scanned repo's field names, routes and paths reach the page. Written to look like markup, they must stay
    text: no script here parses a string as HTML or as code."""
    for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function",
                 "setTimeout(\"", "setAttribute(\"on", "srcdoc"):
        assert sink not in PAGE[name], sink


def test_the_page_runs_nothing_inline_and_loads_nothing_from_elsewhere():
    page = PAGE["index.html"]
    assert re.findall(r"<script(?![^>]*\bsrc=)[^>]*>", page) == []          # no inline script
    assert re.findall(r"\son[a-z]+\s*=", page) == []                       # no inline handler
    assert " style=" not in page and "<style" not in page                  # no inline style
    places = re.findall(r'(?:src|href)="([^"]+)"', page)
    assert [place for place in places if not place.startswith(("/", "#"))] == []
    for name in ("index.html", "app.css", "app.js", "theme.js"):
        assert "googleapis" not in PAGE[name] and "gstatic" not in PAGE[name] and "@import" not in PAGE[name]


FONTS = ("PlusJakartaSans-Variable.woff2", "PlusJakartaSans-Italic-Variable.woff2", "IBMPlexMono-Regular.woff2",
         "IBMPlexMono-Medium.woff2", "IBMPlexMono-SemiBold.woff2")


def test_the_fonts_are_the_apps_own_served_as_fonts_with_their_licences(client):
    """The user's decision: a data-protection tool shouldn't make a founder's browser contact Google, and
    the page should look right offline. Each @font-face points into the app, and each licence is the OFL's text."""
    declared = re.findall(r"url\('([^']+)'\)", PAGE["app.css"])
    assert sorted(declared) == sorted(f"/fonts/{name}" for name in FONTS)
    for name in FONTS:
        served = client.get(f"/fonts/{name}")
        assert served.status_code == 200 and served.headers["content-type"] == "font/woff2"
        assert served.content[:4] == b"wOF2"
    for licence in ("PlusJakartaSans-OFL.txt", "IBMPlexMono-OFL.txt"):
        assert "SIL OPEN FONT LICENSE Version 1.1" in (STATIC / "fonts" / licence).read_text(encoding="utf-8")


def test_the_page_says_nothing_of_folders_unless_the_developer_switch_is_on(client):
    """The user's rule: with the switch off, only public links and .zip uploads, and no word of folders.
    The words app.js has for the switch are shown only when /api/health says it is on."""
    assert "folder" not in PAGE["index.html"].lower()
    assert client.get("/api/health").json()["folders"] is False
    assert "if (app.health.folders)" in PAGE["app.js"] and 'repo.source === "folder"' in PAGE["app.js"]


def test_the_page_colours_every_verdict_and_every_severity():
    css = PAGE["app.css"]
    for tone in ("not_ready", "review", "no_issues"):
        assert f".tone-{tone}" in css
    for severity in ("high", "medium", "low"):
        assert f".sev-{severity}" in css
    for status in ("fix", "confirm", "met"):
        assert f".badge-{status}" in css
    assert '[data-theme="dark"]' in css and "prefers-color-scheme: dark" in css and "@media print" in css


def test_low_is_a_third_severity_in_the_filter_and_on_the_chips():
    """Agent 5's items from the scan are low, so the filter always offers Low beside
    High and Medium, as the design's chips style it, rather than only when a report happens to hold one."""
    page, script = PAGE["index.html"], PAGE["app.js"]
    assert re.findall(r'<button [^>]*data-severity="(\w+)"[^>]*>(\w+)</button>', page) == [
        ("all", "All"), ("high", "High"), ("medium", "Medium"), ("low", "Low")]
    assert not re.search(r'data-severity="\w+"[^>]*\bhidden\b', page)
    assert 'const SEVERITY_LABELS = { high: "High", medium: "Medium", low: "Low" };' in script
    assert "chip sev-${item.severity}" in script and 'data-severity="low"' not in script


def test_an_item_the_scan_made_shows_the_servers_one_line_in_its_law_box():
    """The binary files and the bundled libraries cite no article. The page draws the
    server's one plain line, as text, in the box an article would fill, and has no words of its own for it."""
    script = PAGE["app.js"]
    assert "} else if (item.law_note) {" in script
    assert 'el("div", { class: "law" }, el("p", { class: "law-none", text: item.law_note }))' in script
    assert "No article applies" not in script and ".law-none {" in PAGE["app.css"]


def test_try_again_on_a_report_is_in_the_not_judged_box_and_takes_the_existing_retry():
    """Shown only when a report has a point not judged, because it sits in the box that is shown only then; it takes
    the same /retry a failed check does, and says the questions won't be asked again."""
    page, script, css = PAGE["index.html"], PAGE["app.js"], PAGE["app.css"]
    box = page[page.index('<div id="not-judged"'):page.index('<div class="card answers">')]
    assert '<button id="not-judged-retry"' in box and ">Try again</button>" in box
    assert "You won't be asked the questions again." in box
    assert '$("not-judged").hidden = !notJudged;' in script
    assert '$("not-judged-retry").addEventListener("click", () => tryAgain("resume"));' in script
    assert ".not-judged-actions" in css.split("@media print")[1]              # a printed report shows no button
