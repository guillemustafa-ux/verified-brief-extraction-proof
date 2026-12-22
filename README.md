# Company briefs where every fact is checked against the page

A small Python module that turns a company's homepage and about page into a short brief (what
they sell, who they sell to, anything notable) and **drops any fact whose supporting sentence is
not on the page, or whose numbers and names are not in that sentence**. Every kept fact carries a
sentence copied from the page by the code, plus the URL.

It runs offline: the model is a scripted fake and the pages are fixtures, so the tests and the
demo need no API key and no network.

```bash
pip install -e ".[test]"
pytest                 # 29 tests
python -m brief.demo   # the table below
```

## What the demo shows

The fake model returns 7 facts about two made-up pages: 5 true and 2 invented. Each fact goes
through three checks:

```
check                   kept  false kept  true dropped
trust the model            7           2             0
exact quote only           4           1             2
verified (this repo)       5           0             0
```

- **Trust the model** keeps the invented seed round and the invented "3,000 stores across Europe".
- **Exact quote only** fixes one and causes two new problems. It drops two true facts because the
  model's quote was a paraphrase in one and had curly quotes in the other. It also keeps "3,000
  stores across Europe", because that fact quotes a real sentence ("sold in more than 300 stores")
  word for word.
- **Verified** keeps the 5 true facts and drops the 2 invented ones. The demo prints why:

```
- 'Raised a $5M seed round in 2025': cited sentence 12 does not exist; supporting quote not found on the page
- 'Sold in more than 3,000 stores across Europe': claim states '3000', 'Europe' but the supporting sentence does not
```

`tests/test_verify.py::test_demo_table_matches_the_readme` pins that table.

## How the check works ([`brief/verify.py`](brief/verify.py))

**1. Is the evidence on the page?**
- The page text is split into numbered sentences, and the model cites a sentence number
  ([`brief/llm.py`](brief/llm.py), `SYSTEM_PROMPT`).
- When the number exists and the model's quote (if any) still resembles that sentence
  (ratio ≥ 0.60), the evidence is that sentence, copied by the code. The model's quote never
  reaches the brief, so a light paraphrase cannot sink a true fact; a heavy one can (last point
  below).
- When there is only a quote, it is tried as an exact match first. Then it is tried after
  normalizing curly quotes, dashes, case, punctuation and line breaks; a quote with "…" must match
  its pieces in order. Last, it is tried as a fuzzy match against each sentence (ratio ≥ 0.85).
- A fuzzy match keeps the page's sentence as the evidence, not the quote.
- A quote that does not resemble the sentence it cites (ratio < 0.60) is looked up across the
  whole page. A wrong sentence number gets corrected this way, or the fact is dropped.

**2. Does the evidence support the claim?**
- Every number and every capitalized name in the claim has to appear in the evidence sentence.
- The company's own name and the claim's first word are exempt.
- This catches invented numbers and names cited with a real sentence, except a name placed as
  the claim's first word and numbers written as words.

## When a site needs a headless browser ([`brief/fetch.py`](brief/fetch.py), `decide()`)

The test is whether the plain HTTP response has enough text once menus, cookie banners and
footers are removed. Whether the site uses a JavaScript framework is not the test.

- **60+ words of content**: use it as is. A server-rendered Next.js page has `__next` in it and
  still needs no browser (`tests/fixtures/nextjs_ssr.html`).
- **Thin and looks like a client-side app** (an empty `#root` / `#__next` / `#app` mount point,
  a `<noscript>` asking for JavaScript, an Angular root, 3+ external scripts): render it with
  Playwright (`tests/fixtures/spa_shell.html`).
- **Thin with no app shell**: a browser would not add text. It is a short page, or a block or
  error page (`tests/fixtures/blocked.html`).

## Batch runs ([`brief/pipeline.py`](brief/pipeline.py))

- Companies run concurrently, behind a semaphore.
- Network errors, API errors and model replies that fail the Pydantic schema are retried with
  exponential backoff and jitter.
- A company that keeps failing, or hits a non-retryable error such as a 404, is skipped with the
  reason recorded, and the batch keeps going.
- Tokens are counted per company, including the attempts that failed, and turned into cost with
  prices you set (`Price`). No price is hardcoded.
- `summarize()` reports the success rate and the number of dropped facts.

## Everything here is made up

**Acme Refill** and the other companies in the fixtures are not real, and the `.example` domains
do not resolve. The model is a scripted fake. **The author wrote the pages and the model's reply,
and planted the 2 invented facts on purpose.** So this shows the method; it is not a measured
accuracy on real websites.

## Limits

- **Not run against real websites or a real model.** `fetch_page()`, which does the HTTP call
  and the Playwright fallback, is not exercised by the tests, and there are no OpenAI or
  Anthropic adapters. A provider plugs in through `LLMClient.complete()`.
- **The support check is not a full meaning check.** It looks for numbers and capitalized names
  only. "Sells to large supermarkets", citing "independent grocery stores", passes; that case is
  pinned as a known limit in `tests/test_verify.py`. Catching it needs a second pass that asks a
  model whether the sentence supports the claim, measured against hand-checked briefs.
- **The support check also drops some true facts** when the claim writes a number or a name
  differently from the page ("US" for "United States", "4" for "four"). Each drop is reported
  with its reason.
- **No minimum quote length.** With no sentence number, a one-word quote such as "our" matches
  the first sentence that contains it.
- **A block page served with HTTP 200** is treated as a short page: it goes to the model, and the
  company counts as `ok` with zero facts.
- **No SSRF guard in `fetch_page()`.** It follows redirects and does not block private, loopback
  or link-local addresses, so a site could send it to an internal address. Before running it on
  URLs you do not control: allow only http and https, resolve the host and reject private ranges
  on every redirect hop, and keep the browser behind an egress filter.
- **The thresholds** (0.85, 0.60, 60 words) were set on these fixtures, not tuned on real data.
- **Sentence splitting** reads leaf blocks only. Text placed directly inside a `div` that also
  holds paragraphs is skipped.
- **The output schema** in [`brief/models.py`](brief/models.py) is a stand-in for the one a real
  project would use.

## License

MIT. See [`LICENSE`](LICENSE).
