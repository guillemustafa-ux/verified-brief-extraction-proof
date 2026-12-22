"""Run many companies at once: retry transient errors, skip a company that keeps failing,
and record token cost per company. One company's failure never stops the batch."""

from __future__ import annotations

import asyncio
import logging
import random
from collections.abc import Awaitable, Callable

from pydantic import ValidationError

from .clean import extract_sentences
from .fetch import TransientError, find_about_url
from .llm import SYSTEM_PROMPT, LLMClient, Price, build_prompt
from .models import Brief, CompanyResult, ModelOutput
from .verify import verify_facts

log = logging.getLogger("brief")

Fetcher = Callable[[str], Awaitable[str]]  # url -> HTML (wrap fetch.fetch_page, which returns (html, Decision))


class BadModelOutput(Exception):
    """The model's reply did not validate against the output schema. Retried like a 5xx."""


class Usage:
    def __init__(self) -> None:
        self.input_tokens = 0
        self.output_tokens = 0


async def research_company(company: str, website: str, fetch: Fetcher, llm: LLMClient,
                           usage: Usage) -> Brief:
    home_html = await fetch(website)
    sentences = extract_sentences(home_html, website)
    about = find_about_url(home_html, website)
    if about:
        sentences += extract_sentences(await fetch(about), about, start_id=len(sentences))
    if not sentences:
        raise ValueError("no text left after removing menus, banners and footers")

    result = await llm.complete(SYSTEM_PROMPT, build_prompt(company, sentences))
    usage.input_tokens += result.input_tokens  # counted before parsing: a bad reply still costs
    usage.output_tokens += result.output_tokens
    try:
        output = ModelOutput.model_validate_json(result.text)
    except ValidationError as exc:
        raise BadModelOutput(f"{exc.error_count()} schema error(s)") from exc

    kept, dropped = verify_facts(output.facts, sentences, company)
    brief = Brief(company=company, website=website, dropped=dropped)
    for fact in kept:
        getattr(brief, fact.field).append(fact)
    return brief


async def run_company(company: str, website: str, fetch: Fetcher, llm: LLMClient, price: Price,
                      max_attempts: int = 3, base_delay: float = 1.0,
                      sleep: Callable[[float], Awaitable[None]] = asyncio.sleep) -> CompanyResult:
    usage = Usage()
    reason = ""
    attempt = 0
    for attempt in range(1, max_attempts + 1):
        try:
            brief = await research_company(company, website, fetch, llm, usage)
        except (TransientError, BadModelOutput) as exc:
            reason = f"{type(exc).__name__}: {exc}"
            log.warning("%s attempt %d/%d failed: %s", company, attempt, max_attempts, reason)
            if attempt < max_attempts:
                await sleep(base_delay * 2 ** (attempt - 1) * (0.5 + random.random()))
            continue
        except Exception as exc:  # not retryable (404, no text, a bug): skip, keep the batch going
            reason = f"{type(exc).__name__}: {exc}"
            break
        else:
            cost = price.cost(usage.input_tokens, usage.output_tokens)
            log.info("%s ok in %d attempt(s): %d in / %d out tokens, $%.4f, %d facts dropped",
                     company, attempt, usage.input_tokens, usage.output_tokens, cost,
                     len(brief.dropped))
            return CompanyResult(company=company, website=website, status="ok", attempts=attempt,
                                 brief=brief, input_tokens=usage.input_tokens,
                                 output_tokens=usage.output_tokens, cost_usd=cost)
    cost = price.cost(usage.input_tokens, usage.output_tokens)
    log.error("%s skipped after %d attempt(s): %s ($%.4f spent)", company, attempt, reason, cost)
    return CompanyResult(company=company, website=website, status="skipped", attempts=attempt,
                         skip_reason=reason, input_tokens=usage.input_tokens,
                         output_tokens=usage.output_tokens, cost_usd=cost)


async def run_batch(companies: list[tuple[str, str]], fetch: Fetcher, llm: LLMClient,
                    price: Price, concurrency: int = 5, **kwargs) -> list[CompanyResult]:
    """Results come back in input order, one per company, ok or skipped."""
    gate = asyncio.Semaphore(concurrency)

    async def one(name: str, url: str) -> CompanyResult:
        async with gate:
            return await run_company(name, url, fetch, llm, price, **kwargs)

    return list(await asyncio.gather(*(one(n, u) for n, u in companies)))


def summarize(results: list[CompanyResult]) -> dict:
    ok = [r for r in results if r.status == "ok"]
    return {
        "companies": len(results),
        "ok": len(ok),
        "skipped": len(results) - len(ok),
        "success_rate": round(len(ok) / len(results), 3) if results else 0.0,
        "facts_kept": sum(len(r.brief.sells) + len(r.brief.sells_to) + len(r.brief.notable)
                          for r in ok),
        "facts_dropped": sum(len(r.brief.dropped) for r in ok),
        "cost_usd": round(sum(r.cost_usd for r in results), 6),
    }
