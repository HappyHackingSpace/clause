"""`clause find`: the privacy policy, terms and cookie policy URLs of a site, found without a model.

Discovery is the first step of every analysis; this runs only that step, so it needs no
API key and answers in about a second per site.
"""

import json
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from urllib.parse import urlsplit

import click

from clause.discovery import (
    DOC_TYPES,
    FINDABLE_TYPES,
    _is_document_like,
    get_profile,
    resolve_document_url,
)
from clause.parallel import map_bounded

__all__ = ["doc_types_for", "find_documents", "main"]

_SITE_JOBS = 4


def doc_types_for(choice: str) -> tuple[str, ...]:
    """The document types a ``--type`` choice names: "both" is privacy and terms, "all" every type."""
    return {"both": DOC_TYPES, "all": FINDABLE_TYPES}.get(choice, (choice,))


def find_documents(url: str, doc_types: tuple[str, ...] = DOC_TYPES) -> dict[str, Any]:
    """The document URL discovery picks for each type, with how it was found.

    ``status`` is "found" (discovered from the site), "given" (``url`` already is that
    document) or "not_found" (``url`` is then ``None``).
    """
    documents: dict[str, dict[str, Any]] = {}
    # All types at once, as ``analyze`` does: each lookup is mostly waiting on the network.
    with ThreadPoolExecutor(max_workers=max(1, len(doc_types))) as pool:
        resolved_all = list(pool.map(lambda t: resolve_document_url(url, t), doc_types))
    for doc_type, (resolved, original) in zip(doc_types, resolved_all):
        if original is not None:
            documents[doc_type] = {"status": "found", "url": resolved}
            continue
        parts = urlsplit(url)
        given = _is_document_like(f"{parts.path}?{parts.query}", get_profile(doc_type))
        documents[doc_type] = (
            {"status": "given", "url": url}
            if given
            else {"status": "not_found", "url": None}
        )
    return {"site": url, "documents": documents}


def _normalize(url: str) -> str:
    return url if "://" in url else f"https://{url}"


@click.command(name="find")
@click.argument("urls", nargs=-1, required=True)
@click.option(
    "--type",
    "doc_type",
    type=click.Choice([*FINDABLE_TYPES, "both", "all"]),
    default="both",
    show_default=True,
    help="Which document to look for: both is privacy and terms, all adds the cookie policy.",
)
@click.option(
    "--json",
    "as_json",
    is_flag=True,
    help="Print JSON: one object, or a list for several sites.",
)
def main(urls: tuple[str, ...], doc_type: str, as_json: bool) -> None:
    """Find the privacy policy, terms of service or cookie policy links of sites. Uses no model."""
    types = doc_types_for(doc_type)
    sites = list(dict.fromkeys(_normalize(u) for u in urls))
    reports = map_bounded(lambda site: find_documents(site, types), sites, _SITE_JOBS)
    if as_json:
        click.echo(json.dumps(reports[0] if len(reports) == 1 else reports, indent=2))
        return
    width = max(len(t) for t in types)
    for report in reports:
        click.echo(report["site"])
        for kind, doc in report["documents"].items():
            where = doc["url"] if doc["url"] else click.style("not found", fg="yellow")
            click.echo(f"  {kind:<{width}}  {where}")
