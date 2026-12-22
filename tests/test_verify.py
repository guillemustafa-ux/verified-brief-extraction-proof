import pytest

from brief.demo import acme_sentences, compare
from brief.models import ClaimedFact
from brief.verify import verify_facts

S = acme_sentences()
TEXT = {s.id: s.text for s in S}


def check(**kw):
    kept, dropped = verify_facts([ClaimedFact(**kw)], S, "Acme Refill")
    return (kept[0] if kept else None), (dropped[0] if dropped else None)


def test_exact_quote_is_kept():
    kept, _ = check(field="sells", claim="Refillable cleaning products",
                    quote="refillable cleaning products for the home")
    assert kept.match == "exact" and kept.evidence == TEXT[1]


def test_curly_quotes_and_line_breaks_still_match():
    kept, _ = check(field="sells_to", claim="Ships across the United States",
                    quote="“Our concentrates ship in recyclable\n pouches to customers across the United States”")
    assert kept.match == "normalized" and kept.evidence == TEXT[2]


def test_quote_with_an_ellipsis_matches_its_fragments_in_order():
    kept, _ = check(field="notable", claim="Hiring for retail partnerships",
                    quote="We are hiring a head of retail partnerships … wholesale program")
    assert kept.match == "normalized" and kept.evidence == TEXT[10]
    _, dropped = check(field="notable", claim="Hiring for retail partnerships",
                       quote="wholesale program … We are hiring")  # right words, wrong order
    assert dropped is not None


def test_light_paraphrase_without_id_keeps_the_page_sentence_not_the_model_wording():
    quote = "Our concentrates are shipped in recyclable pouches to customers across the United States"
    kept, _ = check(field="sells_to", claim="Ships in recyclable pouches", quote=quote)
    assert kept.match == "fuzzy"
    assert kept.evidence == TEXT[2] and kept.evidence != quote


def test_heavy_paraphrase_without_id_is_dropped():
    _, dropped = check(field="sells_to", claim="Delivers nationwide",
                       quote="We deliver nationwide in compostable bags")
    assert dropped.reason == "supporting quote not found on the page"


def test_sentence_id_makes_a_paraphrased_quote_harmless():
    # The model's quote is a paraphrase of sentence 6, so an exact-quote check would fail
    # this true fact. The ID points at the sentence; the evidence is copied from the page.
    kept, _ = check(field="sells_to", claim="Independent grocery stores and zero-waste shops",
                    sentence_id=6,
                    quote="We sell to independent grocers and zero-waste stores that carry our refill stations.")
    assert kept.match == "sentence_id" and kept.evidence == TEXT[6]


def test_wrong_sentence_id_is_corrected_from_the_quote():
    kept, _ = check(field="notable", claim="Hiring a head of retail partnerships", sentence_id=1,
                    quote="We are hiring a head of retail partnerships to grow our wholesale program.")
    assert kept.evidence == TEXT[10] and kept.match == "exact"


def test_real_sentence_cited_for_invented_specifics_is_dropped():
    _, dropped = check(field="notable", claim="Sold in more than 3,000 stores across Europe",
                       sentence_id=9, quote=TEXT[9])
    assert "'3000'" in dropped.reason and "'Europe'" in dropped.reason


def test_names_the_sentence_does_contain_pass_the_specifics_check():
    kept, _ = check(field="notable", claim="Founded in 2019 in Portland, Oregon", sentence_id=8)
    assert kept is not None


def test_company_name_in_the_claim_is_not_a_missing_specific():
    kept, _ = check(field="sells", claim="Pouches sold by Acme Refill", sentence_id=2)
    assert kept is not None


def test_known_limit_meaning_change_without_new_specifics_passes():
    # Documented limit (README, "Limits"): the specifics check only looks for numbers and
    # capitalized names. A claim that bends the meaning with ordinary words gets through.
    kept, _ = check(field="sells_to", claim="Sells to large supermarkets", sentence_id=6)
    assert kept is not None


@pytest.mark.parametrize("kw, reason", [
    ({"sentence_id": 99}, "cited sentence 99 does not exist"),
    ({}, "no supporting sentence given"),
    ({"sentence_id": 12, "quote": "We raised a seed round"},
     "cited sentence 12 does not exist; supporting quote not found on the page"),
])
def test_drop_reasons(kw, reason):
    _, dropped = check(field="notable", claim="Something notable", **kw)
    assert dropped.reason == reason


def test_demo_table_matches_the_readme():
    rows = {r["check"]: (r["kept"], r["false_kept"], r["true_dropped"]) for r in compare()}
    assert rows == {
        "trust the model": (7, 2, 0),
        "exact quote only": (4, 1, 2),
        "verified (this repo)": (5, 0, 0),
    }
