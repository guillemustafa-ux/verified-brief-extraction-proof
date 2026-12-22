"""Strip menus, cookie banners and footers, then split what is left into numbered sentences."""

from __future__ import annotations

import re

from bs4 import BeautifulSoup

from .models import Sentence

# Tags that never hold the content a brief is about.
_DROP_TAGS = ["script", "style", "noscript", "template", "svg", "iframe", "form",
              "nav", "header", "footer", "aside"]
# ARIA landmarks for site chrome: banner = site header, contentinfo = footer.
_DROP_ROLES = {"navigation", "banner", "contentinfo", "dialog", "alertdialog"}
# Cookie/consent widgets usually come as plain divs, so they are matched by id/class.
_CONSENT = re.compile(r"cookie|consent|gdpr|onetrust|cc-window|cookiebot", re.I)
_BLOCK_TAGS = ["p", "li", "h1", "h2", "h3", "h4", "h5", "h6", "td", "th",
               "blockquote", "figcaption", "dd", "dt", "div", "section", "article"]
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"“‘(])")
_MIN_WORDS = 4  # drops leftovers like "Shop now" or "Learn more"


def _is_chrome(tag) -> bool:
    if tag.get("role") in _DROP_ROLES or tag.get("aria-modal") == "true":
        return True
    marker = " ".join([tag.get("id") or ""] + list(tag.get("class") or []))
    return bool(marker and _CONSENT.search(marker))


def visible_text_blocks(html: str) -> list[str]:
    """Text of the page after removing site chrome, one entry per block element."""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(_DROP_TAGS):
        tag.decompose()
    for tag in [t for t in soup.find_all(True) if _is_chrome(t)]:
        if not tag.decomposed:
            tag.decompose()
    body = soup.body or soup
    blocks: list[str] = []
    for el in body.find_all(_BLOCK_TAGS):
        # Only leaf-ish blocks: skip containers whose text is repeated by a child block.
        if el.find(_BLOCK_TAGS):
            continue
        text = " ".join(el.get_text(" ", strip=True).split())
        if text:
            blocks.append(text)
    return blocks


def extract_sentences(html: str, url: str, start_id: int = 0) -> list[Sentence]:
    """Numbered sentences of one page. Duplicates (repeated taglines) are kept once."""
    seen: set[str] = set()
    sentences: list[Sentence] = []
    for block in visible_text_blocks(html):
        for part in _SENTENCE_END.split(block):
            part = part.strip()
            if len(part.split()) < _MIN_WORDS or part in seen:
                continue
            seen.add(part)
            sentences.append(Sentence(id=start_id + len(sentences), text=part, url=url))
    return sentences


def word_count(html: str) -> int:
    return sum(len(b.split()) for b in visible_text_blocks(html))
