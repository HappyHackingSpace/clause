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
NOISE = (
    '<a href="#" onclick="openConsent()">Cookie settings</a>'
    '<a href="/cookies/settings">Cookie settings</a>'
    '<a href="/recipes/chocolate-chip-cookies">Cookies</a>'
)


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


POLICY = "We use cookies, small files your browser stores, and process personal data with them. "
RECIPE = (
    "Chocolate chip cookies: butter, sugar, flour. Bake our cookies for 12 minutes. "
)


@pytest.mark.parametrize(
    ("pages", "expected"),
    [
        (
            {"https://x.com/cookies": ("https://x.com/legal/cookies", POLICY * 20)},
            "https://x.com/cookies",
        ),
        # Short, but a policy all the same.
        (
            {"https://x.com/cookies": ("https://x.com/cookies", POLICY * 6)},
            "https://x.com/cookies",
        ),
        # booking.com sends "/cookies" to a hotel search.
        (
            {
                "https://x.com/cookies": (
                    "https://x.com/searchresults.html",
                    "Hotels in Oslo. " * 80,
                )
            },
            "https://x.com/",
        ),
        # A profile page named for the path, empty without a browser (github.com/cookie-policy).
        ({"https://x.com/cookies": ("https://x.com/cookies", "")}, "https://x.com/"),
        # A bakery's page says "cookies" but nothing a policy says.
        (
            {"https://x.com/cookies": ("https://x.com/cookies", RECIPE * 20)},
            "https://x.com/",
        ),
        # A live page that is something else does not end the search.
        (
            {
                "https://x.com/cookies": ("https://x.com/cookies", RECIPE * 20),
                "https://x.com/cookie-policy": (
                    "https://x.com/cookie-policy",
                    POLICY * 20,
                ),
            },
            "https://x.com/cookie-policy",
        ),
    ],
)
def test_a_guessed_cookie_path_must_read_as_the_policy(monkeypatch, pages, expected):
    def get(url, **kw):
        if url in pages:
            landed, text = pages[url]
            return SimpleNamespace(text=text, url=landed, content=b"")
        return (
            SimpleNamespace(text="<p>Home</p>", url="https://x.com/", content=b"")
            if url == "https://x.com"
            else None
        )

    monkeypatch.setattr(discovery, "_http_get", get)
    monkeypatch.setattr(discovery, "_response_text", lambda resp: resp.text)
    monkeypatch.setattr(discovery, "_get_sitemaps_from_robots", lambda base: [])
    monkeypatch.setattr(discovery, "_head_ok", lambda url, **kw: url in pages)
    assert discovery.resolve_document_url("https://x.com/", "cookies")[0] == expected


@pytest.mark.parametrize(
    ("url", "given"),
    [
        ("https://x.com/legal/cookies", True),
        ("https://x.com/cookie-policy", True),
        ("https://x.com/cookies/settings", False),
        ("https://x.com/recipes/chocolate-chip-cookies", False),
    ],
)
def test_a_cookie_url_given_directly_must_name_the_policy(monkeypatch, url, given):
    monkeypatch.setattr(discovery, "_http_get", lambda url, **kw: None)
    monkeypatch.setattr(discovery, "_get_sitemaps_from_robots", lambda base: [])
    monkeypatch.setattr(discovery, "_head_ok", lambda url, **kw: False)
    status = find.find_documents(url, ("cookies",))["documents"]["cookies"]["status"]
    assert (status == "given") is given


def _site(monkeypatch, pages):
    def get(url, **kw):
        html = pages.get(url.rstrip("/"))
        return (
            None if html is None else SimpleNamespace(text=html, url=url, content=b"")
        )

    monkeypatch.setattr(discovery, "_http_get", get)
    monkeypatch.setattr(discovery, "_response_text", lambda resp: resp.text)
    monkeypatch.setattr(discovery, "_get_sitemaps_from_robots", lambda base: [])
    monkeypatch.setattr(
        discovery, "_head_ok", lambda url, **kw: url.rstrip("/") in pages
    )


# spotify.com: the homepage builds its links with JavaScript; its privacy policy links the cookie policy.
PRIVACY_PAGE = (
    '<a href="#cookies">Cookies</a><a href="/account/cookies">Cookie settings</a>'
    '<a href="/legal/cookies-policy/">Cookie Policy</a>'
)


def test_the_privacy_policy_links_the_cookie_policy(monkeypatch):
    _site(
        monkeypatch,
        {
            "https://x.com": '<a href="/legal/privacy-policy/">Privacy Policy</a>',
            "https://x.com/legal/privacy-policy": PRIVACY_PAGE + POLICY * 20,
            "https://x.com/legal/cookies-policy": POLICY * 20,
        },
    )
    found = find.find_documents("https://x.com/", ("cookies",))["documents"]["cookies"]
    assert found == {"status": "found", "url": "https://x.com/legal/cookies-policy/"}


@pytest.mark.parametrize(
    "link",
    [
        # A section of the privacy policy itself.
        '<a href="#cookie-policy">Cookie Policy</a>',
        # lemonde.fr's privacy policy lists its ad partners' policies.
        '<a href="https://ads.example/fr/cookie-policy/">Cookie Policy</a>',
    ],
)
def test_the_privacy_policy_links_no_cookie_policy_of_the_site(monkeypatch, link):
    _site(
        monkeypatch,
        {
            "https://x.com": '<a href="/privacy">Privacy Policy</a>',
            "https://x.com/privacy": link + POLICY * 20,
            "https://ads.example/fr/cookie-policy": POLICY * 20,
        },
    )
    assert (
        find.find_documents("https://x.com/", ("cookies",))["documents"]["cookies"][
            "status"
        ]
        == "not_found"
    )


def test_a_linked_cookie_policy_must_load_as_another_page(monkeypatch):
    """A dead link, or one that lands back on the privacy policy, leaves the common paths to try."""
    privacy = '<a href="/old-cookie-policy">Cookie Policy</a><a href="/gone-cookie-policy">Cookie Policy</a>'
    pages = {
        "https://x.com": ("https://x.com/", '<a href="/privacy">Privacy Policy</a>'),
        "https://x.com/privacy": (
            "https://x.com/privacy?utm_source=legal",
            privacy + POLICY * 20,
        ),
        "https://x.com/old-cookie-policy": (
            "https://x.com/privacy?utm_source=legal#cookies",
            POLICY * 20,
        ),
        "https://x.com/cookies": ("https://x.com/cookies", POLICY * 20),
    }

    def get(url, **kw):
        if (hit := pages.get(url.rstrip("/"))) is None:
            return None
        return SimpleNamespace(text=hit[1], url=hit[0], content=b"")

    monkeypatch.setattr(discovery, "_http_get", get)
    monkeypatch.setattr(discovery, "_response_text", lambda resp: resp.text)
    monkeypatch.setattr(discovery, "_get_sitemaps_from_robots", lambda base: [])
    monkeypatch.setattr(
        discovery, "_head_ok", lambda url, **kw: url.rstrip("/") in pages
    )
    monkeypatch.setattr(
        discovery, "_light_verify", lambda url: url.rstrip("/") in pages
    )
    assert (
        discovery.resolve_document_url("https://x.com/", "cookies")[0]
        == "https://x.com/cookies"
    )


def test_a_partners_privacy_policy_lends_no_domain(monkeypatch):
    """The homepage links only a partner's privacy policy: its cookie policy is the partner's."""
    _site(
        monkeypatch,
        {
            "https://x.com": '<a href="https://partner.example/privacy-policy">Privacy Policy</a>',
            "https://partner.example/privacy-policy": (
                '<a href="https://partner.example/cookie-policy">Cookie Policy</a>'
                + POLICY * 20
            ),
            "https://partner.example/cookie-policy": POLICY * 20,
        },
    )
    assert (
        find.find_documents("https://x.com/", ("cookies",))["documents"]["cookies"][
            "status"
        ]
        == "not_found"
    )


def test_a_section_of_the_given_page_is_no_cookie_policy(monkeypatch):
    """The privacy policy given as the start page links its own cookie section."""
    _site(
        monkeypatch,
        {
            "https://x.com": "<p>Home</p>",
            "https://x.com/privacy-policy": '<a href="#cookie-policy">Cookie Policy</a>'
            + POLICY * 20,
        },
    )
    found = find.find_documents("https://x.com/privacy-policy", ("cookies",))[
        "documents"
    ]["cookies"]
    assert found["status"] == "not_found"
