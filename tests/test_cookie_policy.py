"""Grading cookie policies: rubric, clauses, and how the commands take the type (model stubbed)."""

import pytest
from click.testing import CliRunner

import clause
from clause import COOKIE_SCORING_WEIGHTS, analysis
from clause.cli import run as cli
from clause.clauses import CLAUSE_LAW, CLAUSES, drop_denials
from clause.ota import TERMS_TYPES
from clause.prompts import RED_FLAGS, build_user_prompt

DOCUMENT = (
    "We use cookies and similar technologies. By continuing to browse this site, you agree to our use of cookies. "
    "Advertising partners place cookies to show you targeted ads on other sites. "
) * 20


def test_the_prompt_asks_for_every_cookie_category_and_clause():
    prompt = build_user_prompt("We use cookies.", doc_type="cookies")
    assert "We use cookies." in prompt
    for key in [*COOKIE_SCORING_WEIGHTS, *CLAUSES["cookies"]]:
        assert f"{key}" in prompt
    # Privacy checklists and categories belong to the privacy rubric only.
    assert '"disclosures"' not in prompt
    assert '"lawful_basis_and_purpose"' not in prompt


def test_weights_red_flags_and_laws_line_up():
    assert sum(COOKIE_SCORING_WEIGHTS.values()) == 100
    assert {c for _, cats in RED_FLAGS["cookies"] for c in cats} <= set(
        COOKIE_SCORING_WEIGHTS
    )
    assert set(CLAUSE_LAW["cookies"]) <= set(CLAUSES["cookies"])
    # Open Terms Archive files cookie policies under this name.
    assert TERMS_TYPES["cookies"] == "Trackers Policy"


@pytest.mark.parametrize(
    ("quote", "kept"),
    [
        ("By continuing to browse this site, you agree to our use of cookies.", True),
        ("Continuing to browse does not mean you consent to analytics cookies.", False),
        ("We do not use fingerprinting.", False),
    ],
)
def test_a_denial_is_not_the_cookie_practice(quote, kept):
    key = "uses_fingerprinting" if "fingerprint" in quote else "consent_by_browsing"
    assert bool(drop_denials({key: [quote]})) is kept


def test_analyze_grades_a_cookie_policy_with_its_own_rubric(monkeypatch):
    seen: dict[str, object] = {}

    def fake_resolve(url, doc_type):
        seen["resolve"] = doc_type
        return url + "/cookies", url

    def fake_chunk(chunk, model, doc_type, laws=None):
        seen["chunk"] = doc_type
        return {
            "scores": {
                **{k: None for k in COOKIE_SCORING_WEIGHTS},
                "consent_before_tracking": 2,
                "purposes": 8,
            },
            "rationales": {k: "not addressed" for k in COOKIE_SCORING_WEIGHTS},
            "evidence": {
                "consent_before_tracking": "By continuing to browse this site, you agree to our use of cookies."
            },
            "clauses": {
                "consent_by_browsing": "By continuing to browse this site, you agree to our use of cookies.",
                "advertising_cookies": "Advertising partners place cookies to show you targeted ads on other sites.",
                "uses_fingerprinting": "We fingerprint every device.",
            },
        }

    monkeypatch.setattr(analysis, "resolve_document_url", fake_resolve)
    monkeypatch.setattr(
        analysis, "fetch_policy_text", lambda url, prefer="auto": DOCUMENT
    )
    monkeypatch.setattr(analysis, "find_ota_document", lambda url, doc_type: None)
    monkeypatch.setattr(analysis, "analyze_chunk_json", fake_chunk)

    result = clause.analyze(
        "https://example.com", doc_type="cookies", model="fake-model", cache=None
    )
    w = COOKIE_SCORING_WEIGHTS
    expected = (2 * w["consent_before_tracking"] + 8 * w["purposes"]) / (
        w["consent_before_tracking"] + w["purposes"]
    )
    assert seen == {"resolve": "cookies", "chunk": "cookies"}
    assert result.overall_score == pytest.approx(expected * 10, abs=0.01)
    assert set(result.category_scores) == set(COOKIE_SCORING_WEIGHTS)
    # The fingerprinting quote is not in the document, so that clause is not reported.
    assert {c["key"] for c in result.to_dict(report="detailed")["clauses"]} == {
        "consent_by_browsing",
        "advertising_cookies",
    }


def test_both_still_means_privacy_and_terms_and_flows_stays_privacy(monkeypatch):
    seen = []

    def fake_analyze(url, doc_type="privacy", **kw):
        seen.append(doc_type)
        raise clause.FetchError("not_found", url, None)

    monkeypatch.setattr("clause.cli.analyze", fake_analyze)
    CliRunner().invoke(cli, ["example.com", "--doc-type", "both", "--no-cache"])
    assert seen == ["privacy", "terms"]
    out = CliRunner().invoke(
        cli, ["example.com", "--doc-type", "cookies", "--flows", "--report", "detailed"]
    )
    assert out.exit_code != 0 and "--flows reads privacy policies" in out.output
