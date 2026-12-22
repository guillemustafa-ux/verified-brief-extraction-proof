"""Decide whether a page needs a headless browser, and find the about page.

`decide()` and `find_about_url()` are pure functions over HTML and are covered by the tests.
`fetch_page()` does the network work (httpx, then Playwright when `decide()` says so); it is
NOT exercised by the test suite, which runs offline.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from .clean import word_count

MIN_WORDS = 60  # below this, the plain-HTTP response is too thin to brief from

# Empty mount points of client-side apps (React, Next.js, Vue, Angular, Nuxt, Svelte).
_APP_ROOT_IDS = {"root", "app", "__next", "__nuxt", "svelte"}
_NOSCRIPT_JS = re.compile(r"enable javascript|requires javascript|javascript is (disabled|required)", re.I)

Kind = Literal["static", "render", "thin"]


@dataclass(frozen=True)
class Decision:
    kind: Kind  # static: use as is · render: use a headless browser · thin: a browser will not help
    reason: str
    words: int

    @property
    def needs_browser(self) -> bool:
        return self.kind == "render"


def decide(html: str) -> Decision:
    """Classify a plain-HTTP response.

    The test is "is there enough text after removing site chrome?", not "is this a JS
    framework?": a server-rendered Next.js page has `__next` and plenty of text, and does
    not need a browser. A thin page needs one only if it also looks like a client-side app;
    a thin page without an app shell is a short page, or a block or error page, and a
    browser would not add text to it.
    """
    words = word_count(html)
    if words >= MIN_WORDS:
        return Decision("static", f"{words} words of content after cleaning", words)

    soup = BeautifulSoup(html, "html.parser")
    signals: list[str] = []
    for el in soup.find_all(id=True):
        if el.get("id") in _APP_ROOT_IDS and not el.get_text(strip=True):
            signals.append(f"empty #{el['id']} mount point")
    if soup.find(attrs={"ng-version": True}) or soup.find("app-root"):
        signals.append("Angular app root")
    for ns in soup.find_all("noscript"):
        if _NOSCRIPT_JS.search(ns.get_text(" ", strip=True)):
            signals.append("noscript asks for JavaScript")
            break
    scripts = soup.find_all("script", src=True)
    if len(scripts) >= 3:
        signals.append(f"{len(scripts)} external scripts")

    if signals:
        return Decision("render", f"{words} words and " + ", ".join(signals), words)
    return Decision("thin", f"{words} words and no client-side app shell: a browser would not "
                            "add text; use the page as it is (a short page, or a block or "
                            "error page, which the HTTP status usually shows)", words)


_ABOUT_TEXT = re.compile(r"\b(about( us)?|our story|who we are|company)\b", re.I)
_ABOUT_HREF = re.compile(r"/(about|about-us|our-story|who-we-are|company)(/|$|\.html?)", re.I)


def find_about_url(home_html: str, base_url: str) -> str | None:
    """First same-site link that looks like an about page, or None."""
    soup = BeautifulSoup(home_html, "html.parser")
    host = urlparse(base_url).netloc
    for a in soup.find_all("a", href=True):
        url = urljoin(base_url, a["href"])
        if urlparse(url).netloc != host:
            continue
        if _ABOUT_HREF.search(urlparse(url).path) or _ABOUT_TEXT.fullmatch(a.get_text(" ", strip=True) or ""):
            return url
    return None


class TransientError(Exception):
    """Network or API error worth retrying (timeouts, 429, 5xx, connection resets)."""


async def fetch_page(url: str, timeout: float = 20.0) -> tuple[str, Decision]:
    """Plain HTTP first; Playwright only when `decide()` says the page renders client-side.

    Not covered by the offline tests. Needs the optional extras: `pip install .[fetch]` and
    `playwright install chromium`.
    """
    import httpx  # optional dependency

    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=timeout,
                                     headers={"User-Agent": "Mozilla/5.0 (research-brief)"}) as client:
            resp = await client.get(url)
    except (httpx.TimeoutException, httpx.TransportError) as exc:
        raise TransientError(f"{type(exc).__name__}: {exc}") from exc
    if resp.status_code == 429 or resp.status_code >= 500:
        raise TransientError(f"HTTP {resp.status_code}")
    resp.raise_for_status()

    decision = decide(resp.text)
    if not decision.needs_browser:
        return resp.text, decision

    from playwright.async_api import async_playwright  # optional dependency

    async with async_playwright() as p:
        browser = await p.chromium.launch()
        try:
            page = await browser.new_page()
            await page.goto(url, wait_until="networkidle", timeout=timeout * 1000)
            html = await page.content()
        finally:
            await browser.close()
    return html, decide(html)
