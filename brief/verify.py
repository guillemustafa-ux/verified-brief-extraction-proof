"""Check every fact against the page text in code, and drop the ones that fail.

Two separate questions, two checks:

1. Is the evidence on the page? The model is asked to cite a sentence ID. When it does, the
   evidence is that sentence, copied by this code, so a light paraphrase cannot fail a true
   fact (a quote that no longer resembles the cited sentence is looked up across the page
   instead, and the fact is dropped if it is not found). When it only gives a quote, the quote is matched exactly, then after normalizing
   (quotes, dashes, case, punctuation, "..."), then fuzzily against each sentence; a fuzzy
   match keeps the PAGE's sentence as evidence, never the model's wording.
2. Does the evidence support the claim? A real sentence can be cited for an invented claim
   ("sold in 3,000 stores in Europe" citing "sold in more than 300 stores"). Every number and
   every capitalized name in the claim must also be in the evidence. This catches invented
   specifics; it is not a full entailment check (see README, "Limits").
"""

from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher

from .models import ClaimedFact, DroppedFact, Sentence, VerifiedFact

FUZZY_MIN = 0.85       # quote vs page sentence, when the model gave no usable sentence ID
CITED_QUOTE_MIN = 0.60  # quote vs the sentence it cites: below this, the ID is probably wrong

_TRANSLATE = str.maketrans({"“": '"', "”": '"', "„": '"', "‘": "'", "’": "'", "–": "-",
                            "—": "-", "\u00a0": " ", "…": "..."})


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).translate(_TRANSLATE).lower()
    text = re.sub(r"[^\w\s.]", " ", text)  # keep letters, digits, spaces and dots (for "...")
    text = re.sub(r"(?<!\d)\.|\.(?!\d)", " ", text)  # dots only survive inside numbers (3.5)
    return " ".join(text.split())


def _fragments(quote: str) -> list[str]:
    """A quote with "..." in it is several fragments that must appear in order."""
    raw = unicodedata.normalize("NFKC", quote).translate(_TRANSLATE)
    return [f for f in (normalize(p) for p in raw.split("...")) if f]


def _in_order(fragments: list[str], text: str) -> bool:
    pos = 0
    for frag in fragments:
        idx = text.find(frag, pos)
        if idx < 0:
            return False
        pos = idx + len(frag)
    return True


def similarity(quote: str, sentence: str) -> float:
    """Best ratio between the quote and any same-length word window of the sentence."""
    q, s = normalize(quote), normalize(sentence)
    if not q or not s:
        return 0.0
    qw, sw = q.split(), s.split()
    if len(qw) >= len(sw):
        return SequenceMatcher(None, q, s).ratio()
    best = 0.0
    for i in range(len(sw) - len(qw) + 1):
        window = " ".join(sw[i:i + len(qw)])
        best = max(best, SequenceMatcher(None, q, window).ratio())
    return best


def locate_quote(quote: str, sentences: list[Sentence]) -> tuple[Sentence, str] | None:
    """Find the page sentence a quote came from: exact, then normalized, then fuzzy."""
    for s in sentences:
        if quote.strip() and quote.strip() in s.text:
            return s, "exact"
    frags = _fragments(quote)
    if frags:
        for s in sentences:
            if _in_order(frags, normalize(s.text)):
                return s, "normalized"
    scored = [(similarity(quote, s.text), s) for s in sentences]
    if scored:
        score, best = max(scored, key=lambda t: t[0])
        if score >= FUZZY_MIN:
            return best, "fuzzy"
    return None


_NUMBER = re.compile(r"\d[\d,.]*")
_NAME = re.compile(r"\b[A-Z][a-zA-Z]+\b")


def _numbers(text: str) -> set[str]:
    return {n.replace(",", "").rstrip(".") for n in _NUMBER.findall(text)}


def unsupported_specifics(claim: str, evidence: str, company: str = "") -> list[str]:
    """Numbers and capitalized names in the claim that the evidence does not contain."""
    missing = sorted(_numbers(claim) - _numbers(evidence))
    ignore = {w.lower() for w in _NAME.findall(company)}
    words = claim.split()
    first = words[0] if words else ""
    evidence_words = set(normalize(evidence).split())
    for name in _NAME.findall(claim):
        if name == first.strip("\"'(") or name.lower() in ignore:
            continue  # sentence-initial capital, or the company's own name
        if name.lower() not in evidence_words and name not in missing:
            missing.append(name)
    return missing


def verify_facts(claims: list[ClaimedFact], sentences: list[Sentence],
                 company: str = "") -> tuple[list[VerifiedFact], list[DroppedFact]]:
    by_id = {s.id: s for s in sentences}
    kept: list[VerifiedFact] = []
    dropped: list[DroppedFact] = []

    def drop(c: ClaimedFact, reason: str) -> None:
        dropped.append(DroppedFact(field=c.field, claim=c.claim, reason=reason))

    for c in claims:
        found: tuple[Sentence, str] | None = None
        reasons: list[str] = []
        if c.sentence_id is not None and c.sentence_id in by_id:
            cited = by_id[c.sentence_id]
            if c.quote and similarity(c.quote, cited.text) < CITED_QUOTE_MIN:
                # The quote does not resemble the sentence it cites: trust neither the ID
                # nor the quote until the quote is found somewhere on the page.
                reasons.append(f"quote does not match cited sentence {c.sentence_id}")
                found = locate_quote(c.quote, sentences)
            else:
                found = (cited, "sentence_id")
        else:
            if c.sentence_id is not None:
                reasons.append(f"cited sentence {c.sentence_id} does not exist")
            if c.quote:
                found = locate_quote(c.quote, sentences)

        if found is None:
            if c.quote:
                reasons.append("supporting quote not found on the page")
            if not reasons:
                reasons.append("no supporting sentence given")
            drop(c, "; ".join(reasons))
            continue

        sentence, how = found
        missing = unsupported_specifics(c.claim, sentence.text, company)
        if missing:
            drop(c, "claim states " + ", ".join(repr(m) for m in missing)
                 + " but the supporting sentence does not")
            continue
        kept.append(VerifiedFact(field=c.field, claim=c.claim, evidence=sentence.text,
                                 url=sentence.url, match=how))
    return kept, dropped
