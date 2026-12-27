"""Discovery finds a site's cookie policy (verification stubbed)."""

from types import SimpleNamespace

import pytest
from click.testing import CliRunner

from clause import discovery, find
from clause.cli import run as cli
from clause.discovery import (
    _collect_link_candidates,
    _pick_best_verified_candidate,
    get_profile,
)

SITE = "https://x.com/"
# A consent dialog's link and a bakery's recipe use the word without naming a policy.
NOISE = '<a href="#" onclick="openConsent()">Cookie settings</a><a href="/recipes/chocolate-chip-cookies">Cookies</a>'


@pytest.fixture(autouse=True)
def _verify_everything(monkeypatch):
    monkeypatch.setattr(discovery, "_light_verify", lambda url: True)
    monkeypatch.setattr(discovery, "_head_ok", lambda url, **kw: True)


def _pick(html, doc_type):
    profile = get_profile(doc_type)
    return _pick_best_verified_candidate(
        _collect_link_candidates(html, SITE, profile=profile),
        profile=profile,
        site=SITE,
    )


@pytest.mark.parametrize(
    ("link", "expected"),
    [
        ('<a href="/p/42">Cookie Policy</a>', "https://x.com/p/42"),
        ('<a href="/legal/cookies">Cookies</a>', "https://x.com/legal/cookies"),
        (
            '<a href="/tr/cerez-politikasi">Çerez Politikası</a>',
            "https://x.com/tr/cerez-politikasi",
        ),
        (
            '<a href="/de/cookie-richtlinie">Cookie-Richtlinie</a>',
            "https://x.com/de/cookie-richtlinie",
        ),
        (
            '<a href="/fr/cookies.html">Politique relative aux cookies</a>',
            "https://x.com/fr/cookies.html",
        ),
        (
            '<a href="/es/politica-de-cookies">Política de cookies</a>',
            "https://x.com/es/politica-de-cookies",
        ),
        (
            '<a href="/nl/cookiebeleid">Cookiebeleid</a>',
            "https://x.com/nl/cookiebeleid",
        ),
    ],
)
def test_the_named_cookie_policy_wins(link, expected):
    html = (
        NOISE
        + '<a href="/privacy">Privacy Policy</a>'
        + link
        + '<a href="/terms">Terms</a>'
    )
    assert _pick(html, "cookies") == expected


def test_the_bare_word_alone_is_no_cookie_policy():
    assert (
        _collect_link_candidates(
            NOISE + '<a href="/privacy">Privacy Policy</a>',
            SITE,
            profile=get_profile("cookies"),
        )
        == []
    )


def test_privacy_and_terms_ignore_the_cookie_policy():
    html = (
        NOISE
        + '<a href="/legal/cookie-policy">Cookie Policy</a><a href="/privacy">Privacy</a><a href="/terms">Terms</a>'
    )
    assert _pick(html, "privacy") == "https://x.com/privacy"
    assert _pick(html, "terms") == "https://x.com/terms"


def test_find_looks_for_the_cookie_policy_only_when_asked(monkeypatch):
    calls = []

    def resolve(url, doc_type="privacy"):
        calls.append(doc_type)
        return (f"{url}/{doc_type}", url)

    monkeypatch.setattr(find, "resolve_document_url", resolve)
    out = CliRunner().invoke(cli, ["find", "e.com", "--type", "all", "--json"])
    assert out.exit_code == 0, out.output
    assert sorted(calls) == ["cookies", "privacy", "terms"]
    assert find.doc_types_for("both") == ("privacy", "terms")
    assert find.doc_types_for("cookies") == ("cookies",)


@pytest.mark.parametrize(
    ("landed", "text", "expected"),
    [
        (
            "https://x.com/legal/cookies",
            "We use cookies to keep you signed in. " * 40,
            "https://x.com/cookies",
        ),
        # booking.com sends "/cookies" to a hotel search.
        (
            "https://x.com/searchresults.html",
            "Hotels in Oslo, from 90 EUR a night. " * 40,
            "https://x.com/",
        ),
        # A profile page named for the path, empty without a browser (github.com/cookie-policy).
        ("https://x.com/cookies", "", "https://x.com/"),
    ],
)
def test_a_guessed_cookie_path_must_read_as_the_policy(
    monkeypatch, landed, text, expected
):
    def get(url, **kw):
        if url == "https://x.com/cookies":
            return SimpleNamespace(text=text, url=landed, content=b"")
        return (
            SimpleNamespace(text="<p>Home</p>", url="https://x.com/", content=b"")
            if url == "https://x.com"
            else None
        )

    monkeypatch.setattr(discovery, "_http_get", get)
    monkeypatch.setattr(discovery, "_response_text", lambda resp: resp.text)
    monkeypatch.setattr(discovery, "_get_sitemaps_from_robots", lambda base: [])
    monkeypatch.setattr(
        discovery, "_head_ok", lambda url, **kw: url == "https://x.com/cookies"
    )
    assert discovery.resolve_document_url("https://x.com/", "cookies")[0] == expected
