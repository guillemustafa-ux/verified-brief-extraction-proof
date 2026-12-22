from pathlib import Path

from brief.clean import extract_sentences
from brief.fetch import decide, find_about_url

F = Path(__file__).parent / "fixtures"
HOME = "https://acme-refill.example/"


def read(name: str) -> str:
    return (F / name).read_text(encoding="utf-8")


def test_menus_cookie_banner_and_footer_are_removed():
    texts = [s.text for s in extract_sentences(read("acme_home.html"), HOME)]
    joined = " ".join(texts)
    for chrome in ["cookies", "Shop all products", "Careers at", "newsletter", "rights reserved"]:
        assert chrome not in joined
    assert "Acme Refill makes plastic-free, refillable cleaning products for the home." in texts
    assert "Where to find us" in texts  # headings stay: they are page content


def test_sentence_ids_continue_across_pages():
    home = extract_sentences(read("acme_home.html"), HOME)
    about = extract_sentences(read("acme_about.html"), HOME + "about", start_id=len(home))
    ids = [s.id for s in home + about]
    assert ids == list(range(len(ids)))
    assert about[0].url == HOME + "about"


def test_static_page_does_not_need_a_browser():
    d = decide(read("acme_home.html"))
    assert d.kind == "static" and not d.needs_browser


def test_client_side_app_shell_needs_a_browser():
    d = decide(read("spa_shell.html"))
    assert d.kind == "render" and d.needs_browser
    assert "empty #root mount point" in d.reason
    assert "noscript asks for JavaScript" in d.reason


def test_server_rendered_nextjs_page_does_not_need_a_browser():
    html = read("nextjs_ssr.html")
    assert 'id="__next"' in html  # a framework marker alone is not the test
    assert decide(html).kind == "static"


def test_thin_page_without_app_shell_is_not_sent_to_a_browser():
    d = decide(read("blocked.html"))
    assert d.kind == "thin" and not d.needs_browser


def test_about_page_is_found_on_the_same_site_only():
    assert find_about_url(read("acme_home.html"), HOME) == HOME + "about"
    external = '<a href="https://other.example/about">About</a><a href="/shop">Shop</a>'
    assert find_about_url(external, HOME) is None
