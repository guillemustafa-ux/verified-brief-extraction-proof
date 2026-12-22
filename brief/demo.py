"""Offline demo: the same scripted model reply checked three ways, then a small batch run.

    python -m brief.demo

Everything comes from tests/fixtures: two made-up pages of a made-up company and a scripted
reply of a fake model. No network, no API key.
"""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path

from .clean import extract_sentences
from .fetch import TransientError
from .llm import FakeLLM, Price
from .models import ClaimedFact, ModelOutput, Sentence
from .pipeline import run_batch, summarize
from .verify import verify_facts

FIXTURES = Path(__file__).resolve().parent.parent / "tests" / "fixtures"
HOME, ABOUT = "https://acme-refill.example/", "https://acme-refill.example/about"
COMPANY = "Acme Refill"


def acme_sentences() -> list[Sentence]:
    home = extract_sentences((FIXTURES / "acme_home.html").read_text(encoding="utf-8"), HOME)
    about = extract_sentences((FIXTURES / "acme_about.html").read_text(encoding="utf-8"), ABOUT,
                              start_id=len(home))
    return home + about


def acme_reply() -> tuple[str, list[bool]]:
    data = json.loads((FIXTURES / "acme_model_reply.json").read_text(encoding="utf-8"))
    return json.dumps(data["reply"]), data["truth"]


def keep_naive(claims: list[ClaimedFact], sentences: list[Sentence]) -> list[int]:
    """Trust the model: keep everything."""
    return list(range(len(claims)))


def keep_exact_quote(claims: list[ClaimedFact], sentences: list[Sentence]) -> list[int]:
    """Keep a fact only if its quote appears character for character on the page."""
    return [i for i, c in enumerate(claims)
            if c.quote and any(c.quote.strip() in s.text for s in sentences)]


def keep_verified(claims: list[ClaimedFact], sentences: list[Sentence]) -> list[int]:
    kept, _ = verify_facts(claims, sentences, COMPANY)
    kept_claims = {(f.field, f.claim) for f in kept}
    return [i for i, c in enumerate(claims) if (c.field, c.claim) in kept_claims]


def compare() -> list[dict]:
    reply, truth = acme_reply()
    claims = ModelOutput.model_validate_json(reply).facts
    sentences = acme_sentences()
    rows = []
    for name, check in [("trust the model", keep_naive), ("exact quote only", keep_exact_quote),
                        ("verified (this repo)", keep_verified)]:
        kept = set(check(claims, sentences))
        rows.append({
            "check": name,
            "kept": len(kept),
            "false_kept": sum(1 for i in kept if not truth[i]),
            "true_dropped": sum(1 for i, t in enumerate(truth) if t and i not in kept),
        })
    return rows


async def demo_batch() -> dict:
    """Three companies: one clean, one that times out twice, one that never answers."""
    pages = {HOME: (FIXTURES / "acme_home.html").read_text(encoding="utf-8"),
             ABOUT: (FIXTURES / "acme_about.html").read_text(encoding="utf-8")}
    flaky_left = {"n": 2}

    async def fetch(url: str) -> str:
        if url.startswith("https://flaky.example") and flaky_left["n"] > 0:
            flaky_left["n"] -= 1
            raise TransientError("ReadTimeout")
        if url.startswith("https://down.example"):
            raise TransientError("ConnectTimeout")
        return pages.get(url) or pages[HOME if url.endswith("/") else ABOUT]

    reply, _ = acme_reply()

    async def no_sleep(_: float) -> None:
        return None

    llm = FakeLLM(replies=[reply, reply])
    results = await run_batch(
        [("Acme Refill", HOME), ("Flaky Co", "https://flaky.example/"),
         ("Down Co", "https://down.example/")],
        fetch, llm, Price(input_per_mtok=1.0, output_per_mtok=5.0),
        concurrency=1, sleep=no_sleep)
    return {"results": [(r.company, r.status, r.attempts, r.skip_reason) for r in results],
            "summary": summarize(results)}


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    print("Acme Refill: 2 pages, fake model returns 7 facts (5 true, 2 invented)\n")
    print(f"{'check':<22}{'kept':>6}{'false kept':>12}{'true dropped':>14}")
    for r in compare():
        print(f"{r['check']:<22}{r['kept']:>6}{r['false_kept']:>12}{r['true_dropped']:>14}")

    print("\nWhy the verified check dropped what it dropped:")
    reply, _ = acme_reply()
    _, dropped = verify_facts(ModelOutput.model_validate_json(reply).facts, acme_sentences(), COMPANY)
    for d in dropped:
        print(f"- {d.claim!r}: {d.reason}")

    print("\nBatch of 3 companies (placeholder prices: USD 1 / 5 per million tokens in / out):")
    out = asyncio.run(demo_batch())
    for company, status, attempts, reason in out["results"]:
        print(f"- {company}: {status} after {attempts} attempt(s)" + (f" ({reason})" if reason else ""))
    print(json.dumps(out["summary"], indent=2))


if __name__ == "__main__":
    main()
