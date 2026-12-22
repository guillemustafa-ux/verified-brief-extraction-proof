import asyncio
from pathlib import Path

from brief.demo import acme_reply
from brief.fetch import TransientError
from brief.llm import FakeLLM, Price
from brief.pipeline import run_batch, run_company, summarize

F = Path(__file__).parent / "fixtures"
HOME_HTML = (F / "acme_home.html").read_text(encoding="utf-8")
ABOUT_HTML = (F / "acme_about.html").read_text(encoding="utf-8")
REPLY, _ = acme_reply()
PRICE = Price(input_per_mtok=1.0, output_per_mtok=5.0)  # placeholder numbers for the math


async def site(url: str) -> str:
    return ABOUT_HTML if url.rstrip("/").endswith("/about") else HOME_HTML


class Sleeps:
    def __init__(self):
        self.calls = []

    async def __call__(self, seconds: float) -> None:
        self.calls.append(seconds)


def run(coro):
    return asyncio.run(coro)


def test_transient_errors_are_retried_with_backoff_then_succeed():
    failures = {"left": 2}

    async def flaky(url):
        if failures["left"]:
            failures["left"] -= 1
            raise TransientError("ReadTimeout")
        return await site(url)

    sleeps = Sleeps()
    r = run(run_company("Acme", "https://a.example/", flaky, FakeLLM([REPLY]), PRICE, sleep=sleeps))
    assert r.status == "ok" and r.attempts == 3
    assert len(sleeps.calls) == 2 and sleeps.calls[1] > sleeps.calls[0] * 0.5


def test_company_that_keeps_failing_is_skipped_cleanly():
    async def down(url):
        raise TransientError("ConnectTimeout")

    sleeps = Sleeps()
    r = run(run_company("Down", "https://d.example/", down, FakeLLM([]), PRICE, sleep=sleeps))
    assert r.status == "skipped" and r.attempts == 3 and r.brief is None
    assert r.skip_reason == "TransientError: ConnectTimeout"
    assert len(sleeps.calls) == 2  # no sleep after the last attempt


def test_non_retryable_error_skips_at_once():
    async def gone(url):
        raise ValueError("HTTP 404")

    sleeps = Sleeps()
    r = run(run_company("Gone", "https://g.example/", gone, FakeLLM([]), PRICE, sleep=sleeps))
    assert r.status == "skipped" and r.attempts == 1 and sleeps.calls == []


def test_invalid_model_output_is_retried_and_its_tokens_still_count():
    llm = FakeLLM(['{"facts": "not a list"}', REPLY])
    r = run(run_company("Acme", "https://a.example/", site, llm, PRICE, sleep=Sleeps()))
    assert r.status == "ok" and r.attempts == 2
    assert r.input_tokens == 2_000 and r.output_tokens == 400
    assert r.cost_usd == PRICE.cost(2_000, 400) == 0.004


def test_llm_api_error_is_retried():
    llm = FakeLLM([TransientError("HTTP 529 overloaded"), REPLY])
    r = run(run_company("Acme", "https://a.example/", site, llm, PRICE, sleep=Sleeps()))
    assert r.status == "ok" and r.attempts == 2


def test_brief_holds_only_verified_facts_with_page_sentences():
    r = run(run_company("Acme Refill", "https://a.example/", site, FakeLLM([REPLY]), PRICE))
    b = r.brief
    facts = b.sells + b.sells_to + b.notable
    assert len(facts) == 5 and len(b.dropped) == 2
    page_text = HOME_HTML + ABOUT_HTML
    assert all(" ".join(f.evidence.split()[:4]) in " ".join(page_text.split()) for f in facts)
    assert {f.url for f in facts} == {"https://a.example/", "https://a.example/about"}


def test_batch_keeps_going_keeps_order_and_respects_concurrency():
    in_flight = {"now": 0, "max": 0}

    async def fetch(url):
        if url.startswith("https://bad"):
            raise TransientError("ConnectTimeout")
        in_flight["now"] += 1
        in_flight["max"] = max(in_flight["max"], in_flight["now"])
        await asyncio.sleep(0.01)
        in_flight["now"] -= 1
        return await site(url)

    companies = [("A", "https://a.example/"), ("Bad", "https://bad.example/"),
                 ("C", "https://c.example/"), ("D", "https://d.example/"), ("E", "https://e.example/")]
    results = run(run_batch(companies, fetch, FakeLLM([REPLY] * 4), PRICE,
                            concurrency=2, sleep=Sleeps()))
    assert [r.company for r in results] == ["A", "Bad", "C", "D", "E"]
    assert [r.status for r in results] == ["ok", "skipped", "ok", "ok", "ok"]
    assert in_flight["max"] <= 2
    s = summarize(results)
    assert s["success_rate"] == 0.8 and s["facts_dropped"] == 8 and s["facts_kept"] == 20
