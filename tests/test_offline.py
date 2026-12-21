"""The app must work with the internet off: nothing may load from an outside address."""

from __future__ import annotations

import importlib
import re
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

STATIC_DIR = Path(__file__).resolve().parents[1] / "app" / "static"
VENDOR_DIR = STATIC_DIR / "vendor"

# First-party files: no outside URL at all. A "//host" URL only counts right after a
# quote, "(" or "=", so that "// comment" lines do not match.
ANY_OUTSIDE_URL = re.compile(
    r"""(?:https?|wss?)://(?!www\.w3\.org/)|["'`(=]\s*//[\w\[]""",
    re.IGNORECASE,
)

# Vendored files may mention URLs in comments and messages, so only loading them counts.
LOADS_OUTSIDE_URL = re.compile(
    r"""
    (?: \b(?:src|href|srcset)\s*=          # HTML attributes and JS property assignments
      | \burl\(                            # CSS url()
      | @import\b                          # CSS @import
      | \bfrom\b | \bimport\b\s*\(?        # JS import
      | \b(?:fetch|importScripts|sendBeacon)\s*\(
      | \bnew\s+(?:Worker|SharedWorker|WebSocket|EventSource)\s*\(
      | \.open\(\s*["'`][A-Z]+["'`]\s*,    # XMLHttpRequest
    )
    \s*["'`]?\s*
    (?:(?:https?|wss?):)?//[\w\[]
    """,
    re.IGNORECASE | re.VERBOSE,
)


def _static_files() -> list[Path]:
    return sorted(p for p in STATIC_DIR.rglob("*") if p.suffix.lower() in {".html", ".css", ".js"})


def _find(pattern: re.Pattern[str], text: str) -> list[tuple[int, str]]:
    """Return (line number, matched snippet) for every line that matches."""
    hits = []
    for number, line in enumerate(text.splitlines(), start=1):
        match = pattern.search(line)
        if match:
            hits.append((number, line[match.start() : match.start() + 80]))
    return hits


def test_static_files_load_nothing_from_outside():
    files = _static_files()
    assert {p.suffix.lower() for p in files} >= {".html", ".css", ".js"}

    problems = []
    for path in files:
        pattern = LOADS_OUTSIDE_URL if VENDOR_DIR in path.parents else ANY_OUTSIDE_URL
        for number, snippet in _find(pattern, path.read_text(encoding="utf-8")):
            problems.append(f"{path.relative_to(STATIC_DIR)}:{number}: {snippet}")

    assert not problems, "Outside addresses in app/static:\n" + "\n".join(problems)


@pytest.mark.parametrize("pattern", [ANY_OUTSIDE_URL, LOADS_OUTSIDE_URL])
@pytest.mark.parametrize(
    "sample",
    [
        '<script src="https://cdn.jsdelivr.net/npm/konva@9.3.18/konva.min.js"></script>',
        '<link href="//fonts.googleapis.com/css2?family=Inter" rel="stylesheet">',
        "<img src=//example.com/a.png>",
        '@import "https://example.com/a.css";',
        "@import url(//example.com/a.css);",
        "body { background: url( 'http://example.com/a.png' ); }",
        'import x from "https://example.com/x.js";',
        'const x = await import("//example.com/x.js");',
        "fetch(`https://example.com/api`)",
        'new Worker("https://example.com/w.js")',
        'importScripts("https://example.com/w.js")',
        'img.src = "https://example.com/a.png";',
    ],
)
def test_detector_catches_outside_loads(pattern, sample):
    assert _find(pattern, sample)


@pytest.mark.parametrize(
    "pattern, sample",
    [
        (ANY_OUTSIDE_URL, '<svg xmlns="http://www.w3.org/2000/svg">'),
        (ANY_OUTSIDE_URL, "const a = 1; // a comment"),
        (ANY_OUTSIDE_URL, 'fetch("/api/datasets")'),
        (LOADS_OUTSIDE_URL, "* http://konvajs.org/"),
        (LOADS_OUTSIDE_URL, '"For more info read https://konvajs.org/docs/"'),
    ],
)
def test_detector_allows_local_and_plain_text_urls(pattern, sample):
    assert not _find(pattern, sample)


def test_vendored_konva_is_present():
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    sources = re.findall(r'<script[^>]*\ssrc="([^"]+)"', html)
    konva = [s for s in sources if "konva" in s]

    assert konva == ["/static/vendor/konva.min.js"]
    assert (STATIC_DIR / konva[0].removeprefix("/static/")).is_file()
    assert (VENDOR_DIR / "konva.LICENSE.txt").is_file()


@pytest.fixture()
def real_app_client(test_client):
    """Client for the real app in app.main.

    app.main reads the config and database at import time, so it is imported fresh
    while test_client has both patched, and forgotten again afterwards.
    """
    sys.modules.pop("app.main", None)
    yield TestClient(importlib.import_module("app.main").app)
    sys.modules.pop("app.main", None)


@pytest.mark.parametrize("path", ["/docs", "/redoc"])
def test_docs_pages_are_disabled(real_app_client, path):
    assert real_app_client.get("/api/datasets").status_code == 200
    assert real_app_client.get(path).status_code == 404
