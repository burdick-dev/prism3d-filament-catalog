"""Fetching a sheet and reading its text.

A sheet is a PDF, or a maker's store page read as one (catalog.datasheets.page). A fetched sheet is
kept under .cache/sheets by its fingerprint, so checking the published records again does not fetch
what is already here.

A fetch follows a redirect only to an HTTPS address on the same site as the address it was given
(:func:`same_site`), and reads at most ``MOST_DOWNLOADED`` bytes, the budget the sources' snapshots
have too (catalog.web): a sheet that leads elsewhere, or is larger, is not fetched.
"""

import hashlib
import io
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import httpx
import pdfplumber

from catalog.datasheets.page import is_page, page_text
from catalog.web import MIB, MOST_DOWNLOADED, client

CACHE = Path(".cache/sheets")

#: The most redirects one fetch follows.
MOST_REDIRECTS = 10
#: Second-level labels under which a country's domains are registered, as "co.uk" or "com.cn": a site
#: there is three labels long.
_SECOND_LEVELS = frozenset({"ac", "co", "com", "edu", "gov", "net", "org"})


def site(host: str) -> str:
    """The domain a host is registered under: "eu.elegoo.com" is "elegoo.com", "www.example.co.uk"
    is "example.co.uk"."""
    labels = host.lower().rstrip(".").split(".")
    long = len(labels) >= 3 and len(labels[-1]) == 2 and labels[-2] in _SECOND_LEVELS
    return ".".join(labels[-3:] if long else labels[-2:])


def same_site(start: str, to: str) -> str | None:
    """Why a redirect from ``start`` to ``to`` is not followed, or ``None`` when it may be: it must be
    HTTPS, and to the same site as ``start``: a CDN under the maker's own domain is, another domain
    is not. No sheet read today redirects across domains (the four that redirect go from elegoo.com
    to www.elegoo.com)."""
    try:
        parts = urlsplit(to)
        host, first = parts.hostname, urlsplit(start).hostname
    except ValueError:
        return "not an address"
    if parts.scheme != "https":
        return "not HTTPS"
    if not host or not first:
        return "no host"
    if site(host) != site(first):
        return "another site"
    return None


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def fingerprint(data: bytes) -> str:
    """What pins a sheet, so a later run can tell whether it changed: a PDF's sha256, or a store page's
    specifications' sha256, since the rest of the page changes daily. A page with no specifications
    is pinned by its bytes."""
    text = page_text(data) if is_page(data) else None
    return sha256(data if text is None else text.encode("utf-8"))


def _copy(known: str) -> bytes | None:
    """The cached PDF with this fingerprint. A store page is never taken from the cache: its copy
    holds the specifications it had, and only fetching it again shows whether they changed."""
    path = CACHE / f"{known}.pdf"
    if not path.exists():
        return None
    data = path.read_bytes()
    return None if is_page(data) else data


def cached(known: str) -> bool:
    """Whether the sheet with this fingerprint is a PDF already in the cache."""
    return _copy(known) is not None


def fetch_sheet(url: str, known: str | None = None, *, redirects: bool = True) -> bytes | str:
    """A sheet's bytes, from the cache when ``known`` names a PDF there; a store page is always
    fetched again. A string says why not.

    A sheet the maker does not serve is unavailable, and that is a string; so is one that redirects
    off its site (:func:`same_site`), or more than ``MOST_REDIRECTS`` times, and one larger than
    ``MOST_DOWNLOADED``. A transfer that breaks after the maker answered is not: it raises, so a
    check cannot pass without the sheet it checks. The copy is kept by its fingerprint, taken from
    the bytes as fetched. Without ``redirects``, no redirect is followed: it is unavailable, and
    the string names where it leads.
    """
    copy = _copy(known) if known else None
    if copy is not None:
        return copy
    at = url
    with client() as http:
        for _ in range(MOST_REDIRECTS + 1):
            try:
                response = http.send(http.build_request("GET", at), stream=True, follow_redirects=False)
            except httpx.HTTPError as error:
                return str(error) or type(error).__name__
            try:
                if response.is_redirect and "location" in response.headers:
                    to = _join(at, response.headers["location"])
                    if not redirects:
                        return (
                            f"HTTP {response.status_code}, a redirect to <{response.headers['location']}> not followed"
                        )
                    refused = same_site(url, to)
                    if refused is not None:
                        return f"HTTP {response.status_code}, a redirect to <{to}>, {refused}; not followed"
                    at = to
                    continue
                if not response.is_success:
                    return f"HTTP {response.status_code}"
                data = _body(response)
                if data is None:
                    return f"larger than {MOST_DOWNLOADED // MIB} MiB; not fetched"
                break
            finally:
                response.close()
        else:
            return f"more than {MOST_REDIRECTS} redirects; not followed"
    CACHE.mkdir(parents=True, exist_ok=True)
    (CACHE / f"{fingerprint(data)}.pdf").write_bytes(data)
    return data


def _join(at: str, location: str) -> str:
    """Where a redirect's ``location`` leads from ``at``; as it is written when it cannot be read, so
    :func:`same_site` refuses it."""
    try:
        return urljoin(at, location)
    except ValueError:
        return location


def _body(response: httpx.Response) -> bytes | None:
    """A response's body, or ``None`` once it is larger than ``MOST_DOWNLOADED``."""
    body = bytearray()
    for chunk in response.iter_bytes():
        body += chunk
        if len(body) > MOST_DOWNLOADED:
            return None
    return bytes(body)


def sheet_text(data: bytes) -> str | None:
    """A sheet's text: a PDF's (:func:`text_of`), or a store page's specifications, ``None`` when the page
    has none."""
    return page_text(data) if is_page(data) else text_of(data)


def text_of(data: bytes) -> str:
    """A PDF's text, every page in order.

    The text is in the order the page draws it, as PDF.js reads it, so a table cell the sheet wraps
    stays beside its row. A gap of a point between letters is a space: many sheets draw no space
    characters.
    """
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        return "\n".join(page.extract_text(x_tolerance=1, use_text_flow=True) or "" for page in pdf.pages)
