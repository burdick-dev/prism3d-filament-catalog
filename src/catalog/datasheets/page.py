"""A maker's store page, read as its sheet: the product's specifications, as text.

Some makers publish no data sheet, but list the same values on each product's page in their own
store. ELEGOO's Shopify pages hold them in a ``<script type="application/json">`` inside the
"specification-wrapper", as ``{category: {title: value}}``. The page's text is the product's name
on its first line, then each category on a line of its own and each specification under it as
"title: value", in the page's order, with any run of whitespace in a title or value closed up:

    ABS
    Physical Properties
    Density: 1.05 g/cm³
    Mechanical Properties
    Tensile Strength (X-Y): 35 ± 1.5 MPa

It is made from the page's bytes alone, the same every time, so the checks quote it as they quote
a PDF's text and ``catalog-verify`` makes it again from the cached page. The rest of the page, its
prices, reviews and stock, changes daily, so a page is pinned by the sha256 of this text, not of
its bytes (catalog.datasheets.pdf.fingerprint).
"""

import html
import json
import re

#: The specifications' JSON, inside the "specification-wrapper".
_specifications = re.compile(
    r"""<div\b[^>]*\bclass="[^"]*\bspecification-wrapper\b[^"]*"[^>]*>\s*"""
    r"""<script\b[^>]*\btype="application/json"[^>]*>(.*?)</script>""",
    re.DOTALL,
)
_og_title = re.compile(r"""<meta\b[^>]*\bproperty="og:title"[^>]*\bcontent="([^"]*)\"""")
_title = re.compile(r"<title\b[^>]*>(.*?)</title>", re.DOTALL | re.IGNORECASE)


def is_page(data: bytes) -> bool:
    """Whether fetched bytes are a web page rather than a PDF."""
    start = data[:1024].lstrip().lower()
    return start.startswith((b"<!doctype html", b"<html"))


def _plain(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def page_text(data: bytes) -> str | None:
    """A store page's specifications as text, or ``None`` when it has none."""
    page = data.decode("utf-8", errors="replace")
    found = _specifications.search(page)
    if found is None:
        return None
    try:
        specifications = json.loads(found[1])
    except ValueError:
        return None
    if not isinstance(specifications, dict):
        return None
    lines: list[str] = []
    for category, entries in specifications.items():
        if not isinstance(entries, dict):
            continue
        given = [(title, value) for title, value in entries.items() if isinstance(value, str) and value.strip()]
        if given:
            lines.append(_plain(category))
            lines.extend(f"{_plain(title)}: {_plain(value)}" for title, value in given)
    if not lines:
        return None
    named = _og_title.search(page) or _title.search(page)
    title = "" if named is None else _plain(html.unescape(named[1]))
    return "\n".join([title, *lines])
